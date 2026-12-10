import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs as NativeDialogs
import QtQuick.Layouts
import Marshmallow.Kit 1.0
import "NoteEditor.js" as NoteEditor
import "NoteOutline.js" as NoteOutline

MallowWindow {
    id: root
    title: qsTr("마시멜로 메모")
    width: 840
    height: 620
    property var entries: []
    property string listError: ""
    property bool trashView: false
    property bool selected: false
    property string noteId: ""
    property double revision: 0
    property bool noteTrashed: false
    property bool notePinned: false
    property string noteTags: ""
    property string tagFilter: ""
    property string sortMode: "recent"
    readonly property var sortModes: ["recent", "oldest", "title"]
    property string originalTitle: ""
    property string originalBody: ""
    property string statusText: host.notesStatus
    property bool navigating: false
    property bool closeConfirmed: false
    property var closeSnapshot: null
    property bool recoveryReady: false
    property bool recoveredDraft: false
    property bool bodySearchOpen: false
    property bool bodyIgnoreCase: false
    onBodyIgnoreCaseChanged: if (bodySearchOpen) rebuildBodyMatches(true)
    property bool replaceOpen: false
    property var replaceSnapshot: null
    readonly property bool replaceReady: selected && !noteTrashed && !previewOpen && replaceOpen
        && bodySearchReady && !replaceField.inputMethodComposing && bodyMatches.length > 0
        && (bodyIgnoreCase || replaceField.text !== bodySearchField.text)
    readonly property bool canReplaceCurrent: replaceReady && activeBodyMatch >= 0
        && editor.text.slice(editor.selectionStart, editor.selectionEnd) !== replaceField.text
    property bool focusMode: false
    property bool focusTools: false
    readonly property bool noteDetailActive: selected && (!pane.compact || pane.detailSelected)
    readonly property bool noteArrangementReady: noteDetailActive && !dialogOpen && !arrangementInputComposing
    readonly property bool arrangementInputComposing: composing || searchField.inputMethodComposing
        || bodySearchField.inputMethodComposing || replaceField.inputMethodComposing
    property bool previewOpen: false
    property string previewHtml: ""
    property var bodyMatches: []
    property int bodyMatchIndex: -1
    readonly property int bodyCharacterCount: NoteEditor.characterCount(editor.text)
    readonly property int activeBodyMatch: bodyMatchIndex >= 0 && bodyMatchIndex < bodyMatches.length
        && editor.selectionStart === bodyMatches[bodyMatchIndex]
        && editor.selectionEnd === bodyMatches[bodyMatchIndex] + bodySearchField.text.length
        ? bodyMatchIndex : -1
    readonly property bool bodySearchReady: bodySearchOpen && !composing && !bodySearchField.inputMethodComposing
    // Destination waiting on the unsaved-changes dialog; "" means a new note.
    property string pendingId: ""
    readonly property bool dialogOpen: switchDialog.visible || closeDialog.visible || trashDialog.visible
        || backupDialog.visible || exportDialog.visible || importDialog.visible
        || exportDocumentDialog.visible || importDocumentDialog.visible
        || recoveryDialog.visible || discardRecoveryDialog.visible
        || tagDialog.visible || tagFilterDialog.visible || formatDialog.visible || replaceDialog.visible
        || managementDialog.visible || outlineDialog.visible
    readonly property bool composing: titleField.inputMethodComposing || editor.inputMethodComposing
    readonly property bool dirty: selected && !noteTrashed &&
        (recoveredDraft || composing || titleField.text !== originalTitle || editor.text !== originalBody)
    onDirtyChanged: scheduleDraft()
    onComposingChanged: scheduleDraft()

    // Start once per burst, not restart on every keystroke: continuous typing
    // still produces a checkpoint about every 750 ms.
    Timer {
        id: draftTimer
        interval: 750
        onTriggered: root.writeCheckpoint()
    }
    function scheduleDraft() {
        if (!recoveryReady || navigating || !host.draftAvailable || host.draftPending) return
        if (composing) {
            draftTimer.stop()
            return
        }
        if (dirty) {
            if (!draftTimer.running) draftTimer.start()
        } else clearCheckpoint()
    }
    function writeCheckpoint() {
        if (!recoveryReady || navigating || !host.draftAvailable || host.draftPending || composing) return
        if (dirty) host.checkpointDraft(titleField.text, editor.text)
        else clearCheckpoint()
    }
    function clearCheckpoint() {
        draftTimer.stop()
        // Never touch the unresolved recovery copy, or another window's slot.
        if (!host.draftAvailable || host.draftPending) return true
        return host.clearDraft().ok
    }
    function restoreDraft() {
        if (dirty || composing || !host.draftPending) return
        const result = host.claimDraft()
        if (!result.ok) return
        trashView = false
        fill({id:"", revision:0, title:result.value.title, body:result.value.body, trashed:0}, true)
        statusText = qsTr("초안을 복구했습니다. 저장하면 별도 메모가 됩니다.")
        refresh()
        editor.forceActiveFocus()
    }

    // Coalesce rapid committed edits; direct navigation, save and clear
    // still refresh immediately and cancel any queued search.
    Timer {
        id: searchDelay
        interval: 180
        onTriggered: root.refresh()
    }
    function refresh() {
        searchDelay.stop()
        const result = host.listTaggedNotes(searchField.text, trashView, sortMode, tagFilter)
        if (result.ok) {
            entries = result.value
            listError = ""
        } else {
            entries = []
            listError = result.error
        }
    }
    function applyTagFilter(value) {
        const next = value.trim()
        const result = host.listTaggedNotes(searchField.text, trashView, sortMode, next)
        if (!result.ok) {
            statusText = result.error
            return
        }
        searchDelay.stop()
        tagFilter = next
        entries = result.value
        listError = ""
        statusText = ""
    }
    function beginTagEdit() {
        if (!selected || !noteId || noteTrashed || dirty || composing) return
        tagDialog.targetId = noteId
        tagDialog.targetRevision = revision
        tagField.text = noteTags
        tagDialog.open()
    }
    function applyTags(id, expectedRevision, value) {
        if (!selected || noteId !== id || revision !== expectedRevision || dirty || composing || noteTrashed) {
            statusText = qsTr("메모가 변경되었습니다. 저장 후 태그를 다시 편집하세요.")
            return
        }
        const result = host.setNoteTags(id, expectedRevision, value)
        if (!result.ok) {
            statusText = result.error
            return
        }
        revision = result.value.revision
        noteTags = result.value.tags
        statusText = qsTr("태그를 저장했습니다.")
        refresh()
    }
    function clearSearch() {
        searchField.clear()
        refresh()
        searchField.forceActiveFocus()
    }
    function fill(note, recovered = false) {
        focusMode = false
        focusTools = false
        navigating = true
        draftTimer.stop()
        recoveredDraft = recovered
        closeBodySearch(false)
        closePreview(false)
        noteId = note.id
        revision = note.revision
        noteTrashed = !!note.trashed
        notePinned = !!note.pinned
        noteTags = note.tags || ""
        originalTitle = recovered ? "" : note.title
        originalBody = recovered ? "" : note.body
        NoteEditor.resetText(titleField, note.title)
        NoteEditor.resetText(editor, note.body)
        selected = true
        pane.detailSelected = true
        navigating = false
        scheduleDraft()
    }
    function openNote(id) {
        const result = host.readNote(id)
        if (!result.ok) {
            statusText = result.error
            return false
        }
        fill(result.value)
        statusText = ""
        return true
    }
    function startNote() {
        trashView = false
        fill({id:"", revision:0, title:"", body:"", trashed:0})
        statusText = qsTr("새 메모입니다. 저장을 눌러 보관하세요.")
        refresh()
        titleField.forceActiveFocus()
    }
    function askBeforeLeaving(id) {
        pendingId = id
        switchDialog.open()
    }
    // The compact back button disappears when the list is shown. Transfer
    // focus to the current tab, without opening the touch keyboard.
    function showNoteList() {
        pane.detailSelected = false
        if (trashView) trashTabButton.forceActiveFocus()
        else notesTabButton.forceActiveFocus()
    }
    function resumeNoteDetail() {
        pane.detailSelected = true
        // Keep the existing editing/search/preview state and selection.
        if (previewOpen) previewText.forceActiveFocus()
        else if (replaceOpen) replaceField.forceActiveFocus()
        else if (bodySearchOpen) bodySearchField.forceActiveFocus()
        else editor.forceActiveFocus()
    }
    function selectNote(id) {
        if (!dirty) {
            if (openNote(id) && pane.compact) resumeNoteDetail()
        }
        // Choosing the note already being edited just returns to the draft.
        else if (id === noteId) resumeNoteDetail()
        else askBeforeLeaving(id)
    }
    function newNote() {
        if (dirty) askBeforeLeaving("")
        else startNote()
    }
    function saveAndMove() {
        if (!save()) {
            // Keep the draft in view next to the reason and recovery actions.
            pane.detailSelected = true
            return
        }
        if (!pendingId) startNote()
        else if (openNote(pendingId)) statusText = qsTr("저장하고 이동했습니다.")
    }
    function discardAndMove() {
        if (composing) {
            statusText = qsTr("입력 중인 글자를 먼저 확정하세요.")
            pane.detailSelected = true
            return
        }
        // Opening replaces the editor text only once the target has loaded,
        // so a failed read never loses the draft.
        if (!pendingId) startNote()
        else openNote(pendingId)
    }
    function openPreview() {
        if (!selected || composing || bodySearchField.inputMethodComposing) return
        const result = host.previewMarkdown(editor.text)
        if (!result.ok) {
            statusText = result.error
            return
        }
        closeBodySearch(false)
        previewHtml = result.value
        previewOpen = true
        previewText.cursorPosition = 0
        previewText.forceActiveFocus()
    }
    function closePreview(restoreFocus) {
        previewOpen = false
        previewHtml = ""
        if (restoreFocus) editor.forceActiveFocus()
    }
    function openBodySearch() {
        if (!selected || composing) return
        closePreview(false)
        pane.detailSelected = true
        bodySearchOpen = true
        bodySearchField.forceActiveFocus()
        bodySearchField.selectAll()
    }
    function closeBodySearch(restoreFocus) {
        bodyRevealGeneration += 1
        closeReplace()
        bodySearchOpen = false
        bodyIgnoreCase = false
        bodyMatchIndex = -1
        bodyMatches = []
        bodySearchField.clear()
        if (restoreFocus) {
            editor.deselect()
            editor.forceActiveFocus()
        }
    }
    function rebuildBodyMatches(selectFirst) {
        if (!bodySearchOpen) return
        bodyRevealGeneration += 1
        bodyMatchIndex = -1
        bodyMatches = NoteEditor.matchStarts(editor.text, bodySearchField.text, bodyIgnoreCase)
        if (selectFirst && bodySearchReady) {
            if (bodyMatches.length) stepBodyMatch(1, true)
            else editor.deselect()
        }
    }
    property double bodyRevealGeneration: 0
    // Use the live document coordinates after layout; never move focus or
    // rebuild the editor. A match larger than the viewport starts at its
    // first line instead of chasing its last line.
    function bodyRevealY(current, origin, extent, viewport, top, bottom, margin) {
        const size = n => Number.isFinite(n) ? Math.max(0,n) : 0;
        const low = Number.isFinite(origin) ? origin : 0;
        const height = size(viewport), high = low + Math.max(0,size(extent)-height);
        let next = Number.isFinite(current) ? current : low;
        if (height > 0 && Number.isFinite(top) && Number.isFinite(bottom) && bottom >= top) {
            const pad = Math.min(size(margin),height/4);
            if (bottom - top + 2*pad > height || top < next + pad) next = top - pad;
            else if (bottom > next + height - pad) next = bottom - height + pad;
        }
        return Math.max(low,Math.min(high,next));
    }
    function queueBodyReveal(start, end) {
        const ticket = ++bodyRevealGeneration;
        const source = editor.text, id = noteId, rev = revision, query = bodySearchField.text, mode = bodyIgnoreCase;
        Qt.callLater(() => {
            if (ticket !== bodyRevealGeneration || !selected || !bodySearchOpen || previewOpen
                    || !editorViewport.visible || source !== editor.text || id !== noteId || rev !== revision
                    || query !== bodySearchField.text || mode !== bodyIgnoreCase || editor.selectionStart !== start || editor.selectionEnd !== end)
                return;
            // Search/replace can deliberately keep focus while the match
            // is selected in the editor. Respect navigation out of both.
            const focus = root.activeFocusItem;
            let local = false;
            for (let ancestor = focus; ancestor; ancestor = ancestor.parent) {
                if (ancestor === editorViewport.parent) { local = true; break; }
            }
            if (!local) return;
            const view = editorViewport.contentItem;
            if (!view || view.height <= 0 || view.dragging) return;
            const first = editor.positionToRectangle(start), last = editor.positionToRectangle(end);
            const top = editor.mapToItem(view.contentItem, first.x, first.y).y;
            const bottom = editor.mapToItem(view.contentItem, last.x, last.y + last.height).y;
            const next = bodyRevealY(view.contentY, view.originY, view.contentHeight, view.height,
                Math.min(top,bottom), Math.max(top,bottom), 12);
            if (Math.abs(next-view.contentY) > 0.01) {
                view.cancelFlick();
                view.contentY = next;
            }
        });
    }
    function stepBodyMatch(direction, fromStart) {
        if (!bodySearchReady) return
        const next = fromStart === true || activeBodyMatch >= 0
            ? NoteEditor.stepMatch(bodyMatches.length, fromStart === true ? -1 : activeBodyMatch, direction)
            : NoteEditor.stepFromSelection(bodyMatches, bodySearchField.text.length,
                                           editor.selectionStart, editor.selectionEnd, direction)
        if (next < 0) return
        bodyMatchIndex = next
        const start = bodyMatches[next]
        const end = start + bodySearchField.text.length
        editor.select(start, end)
        queueBodyReveal(start, end)
    }
    function openReplace(preferQuery) {
        if (!selected || noteTrashed || composing || previewOpen || !bodySearchOpen
                || bodySearchField.inputMethodComposing || replaceField.inputMethodComposing) return
        replaceOpen = true
        // A keyboard user opening Find and Replace for the first time
        // needs to enter the search term, not the replacement.
        const target = preferQuery === true && bodySearchField.text.length === 0
            ? bodySearchField : replaceField
        target.forceActiveFocus()
        target.selectAll()
    }
    function closeReplace() {
        replaceOpen = false
        replaceSnapshot = null
        replaceField.clear()
    }
    function replaceCurrent() {
        if (!canReplaceCurrent || dialogOpen) return
        applyReplacement(editor.text, bodySearchField.text, replaceField.text,
                         bodyMatches[activeBodyMatch], false)
    }
    function askReplaceAll() {
        if (!replaceReady || dialogOpen) return
        // Validate and count now; construct replacement text only after confirmation.
        const plan = NoteEditor.replacementPlan(editor.text, bodySearchField.text, replaceField.text, -1, true, bodyIgnoreCase)
        if (!plan) {
            statusText = qsTr("변경할 항목 또는 본문 길이 한도를 확인하세요.")
            return
        }
        replaceSnapshot = {id:noteId, revision:revision, source:editor.text,
            query:bodySearchField.text, replacement:replaceField.text, count:plan.count, ignoreCase:bodyIgnoreCase}
        replaceDialog.open()
    }
    function confirmReplaceAll() {
        const snapshot = replaceSnapshot
        replaceSnapshot = null
        if (!snapshot || !replaceReady || noteId !== snapshot.id || revision !== snapshot.revision
                || editor.text !== snapshot.source || bodySearchField.text !== snapshot.query
                || replaceField.text !== snapshot.replacement || bodyIgnoreCase !== snapshot.ignoreCase) {
            statusText = qsTr("편집 상태가 변경되었습니다. 다시 확인하세요.")
            return
        }
        applyReplacement(snapshot.source, snapshot.query, snapshot.replacement, -1, true)
    }
    function applyReplacement(source, query, replacement, offset, all) {
        if (!replaceReady || editor.text !== source || bodySearchField.text !== query
                || replaceField.text !== replacement) return
        const edit = NoteEditor.replacementEdit(source, query, replacement, offset, all, bodyIgnoreCase)
        if (!edit) {
            statusText = qsTr("변경할 항목 또는 본문 길이 한도를 확인하세요.")
            return
        }
        navigating = true
        try {
            editor.remove(edit.start, edit.end)
            if (edit.text.length) editor.insert(edit.start, edit.text)
            editor.cursorPosition = edit.caret
        } finally {
            navigating = false
            scheduleDraft()
        }
        rebuildBodyMatches(false)
        // Don't immediately select text newly introduced by the replacement.
        if (!all) {
            const next = bodyMatches.findIndex(at => at >= edit.caret)
            if (next >= 0) {
                bodyMatchIndex = next
                editor.select(bodyMatches[next], bodyMatches[next] + query.length)
            }
        }
        statusText = qsTr("%1개를 바꿨습니다. 저장 전 변경입니다.").arg(edit.count)
    }
    function beginFormat() {
        if (!selected || noteTrashed || composing || previewOpen || bodySearchOpen) return
        formatDialog.targetId = noteId
        formatDialog.source = editor.text
        formatDialog.rangeStart = editor.selectionStart
        formatDialog.rangeEnd = editor.selectionEnd
        formatDialog.command = "bold"
        formatDialog.open()
    }
    function applyFormat(command, id, source, start, end) {
        if (!selected || noteTrashed || composing || previewOpen || bodySearchOpen
                || noteId !== id || editor.text !== source) {
            statusText = qsTr("편집 상태가 변경되었습니다. 다시 시도하세요.")
            return
        }
        const edit = NoteEditor.formatEdit(source, start, end, command)
        if (!edit) {
            statusText = qsTr("적용할 수 있는 범위인지, 본문 길이 한도를 넘지 않는지 확인하세요.")
            return
        }
        // Use TextEdit's public mutation methods, not text assignment.
        // Keep native undo history and suppress intermediate draft writes.
        navigating = true
        try {
            if (edit.end > edit.start) editor.remove(edit.start, edit.end)
            if (edit.text.length) editor.insert(edit.start, edit.text)
            editor.select(edit.selectionStart, edit.selectionEnd)
        } finally {
            navigating = false
            scheduleDraft()
        }
        statusText = qsTr("서식을 적용했습니다.")
    }
    function editBody(redo) {
        if (!selected || noteTrashed || composing) return
        if (redo && editor.canRedo) editor.redo()
        else if (!redo && editor.canUndo) editor.undo()
        editor.forceActiveFocus()
    }
    function toggleFocus() {
        if (!noteArrangementReady) return
        focusMode = !focusMode
        focusTools = false
        resumeNoteDetail()
    }
    function openOutline() {
        if (!noteArrangementReady) return
        outlineDialog.documentSource = editor.text
        outlineDialog.targetId = noteId
        outlineDialog.targetRevision = revision
        outlineDialog.outlineResult = NoteOutline.headings(editor.text)
        outlineDialog.chosen = null
        outlineDialog.open()
    }
    function jumpToHeading(heading, source, id, expectedRevision) {
        if (!noteArrangementReady || source !== editor.text || id !== noteId
                || expectedRevision !== revision) return false
        closePreview(false)
        closeBodySearch(false)
        resumeNoteDetail()
        editor.select(heading.start, heading.end)
        Qt.callLater(() => {
            if (!editor.activeFocus || source !== editor.text || id !== noteId || expectedRevision !== revision
                    || editor.selectionStart !== heading.start || editor.selectionEnd !== heading.end) return
            const view = editorViewport.contentItem
            const rect = editor.positionToRectangle(heading.start)
            const top = editor.mapToItem(view.contentItem, rect.x, rect.y).y
            const minY = view.originY
            const maxY = minY + Math.max(0, view.contentHeight - view.height)
            if (top < view.contentY)
                view.contentY = Math.max(minY, top - 12)
            else if (top + rect.height > view.contentY + view.height)
                view.contentY = Math.min(maxY, top + rect.height - view.height + 12)
        })
        return true
    }
    function findNotes() {
        if (focusMode && arrangementInputComposing) return
        focusMode = false
        focusTools = false
        if (pane.compact) pane.detailSelected = false
        searchField.forceActiveFocus()
        searchField.selectAll()
    }
    function save(asCopy = false) {
        if (!selected || noteTrashed || titleField.inputMethodComposing || editor.inputMethodComposing) {
            statusText = qsTr("입력 중인 글자를 먼저 확정하세요.")
            return false
        }
        const result = host.saveNote(asCopy ? "" : noteId, asCopy ? 0 : revision, titleField.text, editor.text)
        if (!result.ok) {
            statusText = result.error
            return false
        }
        // Do not reassign the editor text after saving; keep selection/cursor.
        navigating = true
        noteId = result.value.id
        revision = result.value.revision
        notePinned = !!result.value.pinned
        noteTags = result.value.tags
        originalTitle = result.value.title
        originalBody = result.value.body
        recoveredDraft = false
        navigating = false
        clearCheckpoint()
        statusText = asCopy ? qsTr("별도 메모로 저장했습니다.") : qsTr("저장했습니다.")
        refresh()
        return true
    }
    function discard() {
        if (composing) {
            statusText = qsTr("입력 중인 글자를 먼저 확정하세요.")
            return
        }
        navigating = true
        closeBodySearch(false)
        closePreview(false)
        NoteEditor.resetText(titleField, originalTitle)
        NoteEditor.resetText(editor, originalBody)
        recoveredDraft = false
        navigating = false
        clearCheckpoint()
        statusText = qsTr("저장하지 않은 변경을 취소했습니다.")
    }
    function exportBackup(url) {
        const result = host.exportNotes(url)
        statusText = result.ok ? qsTr("메모 %1개를 백업했습니다.").arg(result.value) : result.error
    }
    function importBackup(url) {
        const result = host.importNotes(url)
        if (!result.ok) {
            statusText = result.error
            return
        }
        statusText = result.value.conflicts > 0
            ? qsTr("%1개 추가 · 동일 %2개 · 내용 또는 기록이 다른 %3개는 기존 메모 유지 (백업 파일 보관 권장)")
                .arg(result.value.added).arg(result.value.skipped - result.value.conflicts).arg(result.value.conflicts)
            : qsTr("%1개 추가 · 동일 %2개 건너뜀").arg(result.value.added).arg(result.value.skipped)
        // Refresh only the list. Even a dirty editor keeps its identity and text.
        refresh()
    }
    function beginDocumentExport() {
        if (!selected || !noteId || dirty || composing) return
        exportDocumentDialog.targetId = noteId
        exportDocumentDialog.targetRevision = revision
        exportDocumentDialog.open()
    }
    function exportDocument(url, id, expectedRevision) {
        if (!selected || dirty || composing || noteId !== id || revision !== expectedRevision) {
            statusText = qsTr("메모가 변경되었습니다. 저장 후 다시 내보내세요.")
            return
        }
        const result = host.exportNoteDocument(url, id, expectedRevision)
        statusText = result.ok ? qsTr("메모 파일을 저장했습니다.") : result.error
    }
    function importDocument(url) {
        const result = host.importNoteDocument(url)
        if (!result.ok) {
            statusText = result.error
            return
        }
        // Import as a separate saved note without navigating away from a draft.
        refresh()
        statusText = qsTr("새 메모로 가져왔습니다. 메모 탭에서 찾을 수 있습니다.")
    }
    function setPin(pinned) {
        if (!selected || !noteId || noteTrashed || dirty || composing) return
        const result = host.pinNote(noteId, revision, pinned)
        if (!result.ok) {
            statusText = result.error
            return
        }
        // Only metadata changed; do not reset the editor, cursor or selection.
        revision = result.value.revision
        notePinned = !!result.value.pinned
        statusText = pinned ? qsTr("메모를 고정했습니다.") : qsTr("고정을 해제했습니다.")
        refresh()
    }
    function setTrash(trashed) {
        if (!selected || !noteId || dirty) return
        const result = host.trashNote(noteId, revision, trashed)
        if (!result.ok) {
            statusText = result.error
            return
        }
        fill(result.value)
        trashView = trashed
        statusText = trashed ? qsTr("휴지통에 보관했습니다.") : qsTr("메모를 복원했습니다.")
        refresh()
    }

    // Laying the message out in a column avoids the Basic style's
    // implicitHeight binding loop when a narrow window rewraps the dialog.
    component NotesConfirmDialog: MallowConfirmDialog {
        id: confirm
        contentItem: ColumnLayout {
            MallowLabel {
                theme: confirm.theme
                text: confirm.message
                Layout.fillWidth: true
            }
        }
    }

    Component.onCompleted: {
        refresh()
        recoveryReady = true
    }
    function captureCloseApproval() {
        return {id: noteId, revision: revision, title: titleField.text, body: editor.text}
    }
    function closeApprovalCurrent() {
        return closeSnapshot !== null && dirty && !composing
            && closeSnapshot.id === noteId && closeSnapshot.revision === revision
            && closeSnapshot.title === titleField.text && closeSnapshot.body === editor.text
    }
    function acceptClose() {
        if (!closeApprovalCurrent()) {
            closeSnapshot = null
            statusText = composing ? qsTr("입력 중인 글자를 먼저 확정하세요.")
                : qsTr("편집 상태가 변경되었습니다. 다시 확인하세요.")
            return
        }
        closeConfirmed = true
        close()
    }
    function handleWindowClosing(event) {
        const approved = closeConfirmed && closeApprovalCurrent()
        // Approval is consumed by this close event, including a rejected one.
        closeConfirmed = false
        if (composing) {
            event.accepted = false
            closeSnapshot = null
            statusText = qsTr("입력 중인 글자를 먼저 확정하세요.")
            return
        }
        if (dirty && !approved) {
            event.accepted = false
            // Do not stack a second modal or replace its captured approval.
            if (!dialogOpen) {
                closeSnapshot = captureCloseApproval()
                closeDialog.open()
            }
            return
        }
        closeSnapshot = null
        // Best effort: a recovery copy that cannot be removed (full or
        // read-only disk) is offered again next time; it never keeps the
        // window from closing.
        clearCheckpoint()
    }
    onClosing: event => handleWindowClosing(event)
    NotesConfirmDialog {
        id: replaceDialog
        objectName: "replaceAllDialog"
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("모두 바꾸기")
        message: root.replaceSnapshot ? qsTr("현재 본문의 일치 항목 %1개를 바꿉니다. 다른 메모는 변경하지 않습니다.").arg(root.replaceSnapshot.count) : ""
        confirmationText: qsTr("모두 바꾸기")
        onAccepted: root.confirmReplaceAll()
        onRejected: root.replaceSnapshot = null
    }
    NotesConfirmDialog {
        id: closeDialog
        objectName: "notesCloseDialog"
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("저장하지 않은 메모")
        message: root.closeApprovalCurrent()
            ? qsTr("창을 닫으면 저장하지 않은 편집 내용이 사라집니다.")
            : qsTr("편집 상태가 변경되었습니다. 취소하고 다시 확인하세요.")
        confirmationText: qsTr("저장하지 않고 닫기")
        confirmationEnabled: root.closeApprovalCurrent()
        onAccepted: root.acceptClose()
        onRejected: root.closeSnapshot = null
    }
    MallowConfirmDialog {
        id: switchDialog
        objectName: "switchDialog"
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("저장하지 않은 메모")
        message: qsTr("이동하기 전에 편집한 내용을 저장할까요?")
        confirmationText: qsTr("저장하고 이동")
        contentItem: ColumnLayout {
            spacing: 12
            MallowLabel {
                theme: root.theme
                text: switchDialog.message
                Layout.fillWidth: true
            }
            MallowButton {
                objectName: "discardAndMove"
                theme: root.theme
                text: qsTr("저장하지 않고 이동")
                Layout.fillWidth: true
                onClicked: {
                    switchDialog.close()
                    root.discardAndMove()
                }
            }
        }
        onAccepted: root.saveAndMove()
        // Cancel means keep editing, also from the compact list.
        onRejected: pane.detailSelected = true
    }
    MallowConfirmDialog {
        id: recoveryDialog
        objectName: "draftRecoveryDialog"
        property bool wantsDiscard: false
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("저장하지 않은 초안 복구")
        message: qsTr("이전 실행의 복구용 초안이 남아 있습니다. 새 메모로 복구하며 기존 메모는 변경하지 않습니다.")
        confirmationText: qsTr("복구")
        cancelText: qsTr("나중에")
        contentItem: ColumnLayout {
            spacing: 12
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: recoveryDialog.message
            }
            MallowButton {
                theme: root.theme
                objectName: "discardPendingDraft"
                text: qsTr("복구본 삭제…")
                Layout.fillWidth: true
                onClicked: {
                    recoveryDialog.wantsDiscard = true
                    recoveryDialog.close()
                }
            }
        }
        onAccepted: root.restoreDraft()
        onClosed: {
            if (wantsDiscard) {
                wantsDiscard = false
                discardRecoveryDialog.open()
            }
        }
    }
    NotesConfirmDialog {
        id: discardRecoveryDialog
        objectName: "discardDraftDialog"
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("복구본을 삭제할까요?")
        message: qsTr("복구용 초안만 삭제합니다. 저장된 메모는 변경하지 않습니다.")
        confirmationText: qsTr("삭제")
        onAccepted: {
            const result = root.host.discardPendingDraft()
            if (result.ok) root.statusText = qsTr("복구본을 삭제했습니다.")
            root.scheduleDraft()
        }
    }
    NotesConfirmDialog {
        id: trashDialog
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("메모를 휴지통으로 이동할까요?")
        message: qsTr("휴지통에서 언제든지 복원할 수 있습니다.")
        confirmationText: qsTr("이동")
        onAccepted: root.setTrash(true)
    }

    MallowConfirmDialog {
        id: formatDialog
        objectName: "noteFormatDialog"
        property string targetId: ""
        property string source: ""
        property int rangeStart: 0
        property int rangeEnd: 0
        property string command: "bold"
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("Markdown 서식")
        confirmationText: qsTr("적용")
        contentItem: ColumnLayout {
            spacing: 8
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("선택한 본문 또는 현재 줄에 서식을 적용합니다. 체크 전환은 기존 체크 항목에만 적용됩니다.")
            }
            GridLayout {
                columns: 2
                columnSpacing: 8
                rowSpacing: 8
                Layout.fillWidth: true
                Repeater {
                    model: [
                        {key:"heading", label:qsTr("제목")},
                        {key:"bold", label:qsTr("굵게")},
                        {key:"italic", label:qsTr("기울임")},
                        {key:"code", label:qsTr("인라인 코드")},
                        {key:"bullet", label:qsTr("목록")},
                        {key:"quote", label:qsTr("인용")},
                        {key:"checklist", label:qsTr("체크리스트")},
                        {key:"toggleTask", label:qsTr("체크 전환")}
                    ]
                    MallowButton {
                        required property var modelData
                        theme: root.theme
                        objectName: "format_" + modelData.key
                        Layout.fillWidth: true
                        Layout.preferredWidth: 48
                        text: modelData.label
                        primary: formatDialog.command === modelData.key
                        Accessible.description: primary ? qsTr("선택됨") : ""
                        onClicked: formatDialog.command = modelData.key
                    }
                }
            }
        }
        onAccepted: root.applyFormat(command, targetId, source, rangeStart, rangeEnd)
        onClosed: {
            source = ""
            Qt.callLater(() => {
                if (root.visible && root.selected && !root.previewOpen && !root.dialogOpen)
                    editor.forceActiveFocus()
            })
        }
    }
    MallowConfirmDialog {
        id: managementDialog
        objectName: "noteManagementDialog"
        parent: Overlay.overlay
        theme: root.theme
        title: qsTr("메모 관리")
        cancelText: qsTr("닫기")
        confirmationVisible: false
        width: Math.min(420, parent.width - 32)
        height: Math.min(440, parent.height - 32)
        property string targetId: ""
        property double targetRevision: 0
        property string pendingAction: ""
        function request(action) {
            if (pendingAction.length || !presentationRequested) return
            pendingAction = action
            close()
        }
        onClosed: {
            const action = pendingAction
            const id = targetId
            const expectedRevision = targetRevision
            pendingAction = ""
            // Never stack the next modal on top of the outgoing action sheet.
            Qt.callLater(() => {
                if (!root.visible || root.dialogOpen) return
                if (manageNote.visible && manageNote.enabled)
                    manageNote.forceActiveFocus()
                if (!action.length || !root.selected || root.noteId !== id
                        || root.revision !== expectedRevision || root.dirty || root.composing) return
                if (action === "tags") root.beginTagEdit()
                else if (action === "pin") root.setPin(!root.notePinned)
                else if (action === "export") root.beginDocumentExport()
                else if (action === "trash" && !root.noteTrashed) trashDialog.open()
            })
        }
        contentItem: ScrollView {
            id: managementScroll
            contentWidth: availableWidth
            clip: true
            ColumnLayout {
                width: managementScroll.availableWidth
                height: implicitHeight
                spacing: 8
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    visible: root.dirty
                    text: qsTr("메모를 저장하거나 변경을 취소한 뒤 관리할 수 있습니다.")
                }
                MallowButton {
                    theme: root.theme
                    objectName: "editNoteTags"
                    visible: !root.noteTrashed
                    enabled: root.host.notesAvailable && !root.dirty && !root.composing
                    text: root.noteTags.length ? qsTr("태그: %1").arg(root.noteTags) : qsTr("태그 추가")
                    Accessible.name: qsTr("메모 태그 편집: %1").arg(root.noteTags || qsTr("없음"))
                    Layout.fillWidth: true
                    onClicked: managementDialog.request("tags")
                }
                MallowButton {
                    theme: root.theme
                    objectName: "pinNote"
                    visible: !root.noteTrashed
                    enabled: root.host.notesAvailable && !root.dirty && !root.composing
                    text: root.notePinned ? qsTr("고정 해제") : qsTr("메모 고정")
                    Layout.fillWidth: true
                    onClicked: managementDialog.request("pin")
                }
                MallowButton {
                    theme: root.theme
                    objectName: "exportNoteDocument"
                    text: qsTr("내보내기")
                    Accessible.name: qsTr("저장된 메모를 TXT 또는 Markdown으로 내보내기")
                    enabled: root.host.notesAvailable && !root.dirty && !root.composing
                    Layout.fillWidth: true
                    onClicked: managementDialog.request("export")
                }
                MallowButton {
                    theme: root.theme
                    objectName: "moveTrash"
                    visible: !root.noteTrashed
                    enabled: root.host.notesAvailable && !root.dirty && !root.composing
                    text: qsTr("휴지통으로 이동")
                    Layout.fillWidth: true
                    onClicked: managementDialog.request("trash")
                }
            }
        }
    }
    MallowConfirmDialog {
        id: tagDialog
        objectName: "noteTagsDialog"
        property string targetId: ""
        property double targetRevision: 0
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("메모 태그")
        message: qsTr("쉼표로 구분해 최대 8개를 입력하세요. 태그 하나는 최대 24자입니다. 모두 지우면 태그를 제거합니다.")
        confirmationText: qsTr("태그 저장")
        contentItem: ColumnLayout {
            spacing: 8
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: tagDialog.message
            }
            MallowField {
                id: tagField
                theme: root.theme
                objectName: "noteTagsField"
                Accessible.name: qsTr("쉼표로 구분한 메모 태그")
                placeholderText: qsTr("프로젝트, 작업")
                maximumLength: 1024
                Layout.fillWidth: true
                onAccepted: if (!inputMethodComposing) tagDialog.accept()
            }
        }
        onAccepted: if (!tagField.inputMethodComposing)
            root.applyTags(targetId, targetRevision, tagField.text)
    }
    MallowConfirmDialog {
        id: tagFilterDialog
        objectName: "tagFilterDialog"
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("태그별 메모 보기")
        message: qsTr("태그 하나를 정확히 입력하세요. 대소문자는 구분하지 않습니다. 빈칸이면 모든 태그를 표시합니다.")
        confirmationText: qsTr("적용")
        contentItem: ColumnLayout {
            spacing: 8
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: tagFilterDialog.message
            }
            MallowField {
                id: tagFilterField
                theme: root.theme
                objectName: "tagFilterField"
                Accessible.name: qsTr("필터할 태그 이름")
                placeholderText: qsTr("태그 이름")
                maximumLength: 48
                Layout.fillWidth: true
                onAccepted: if (!inputMethodComposing) tagFilterDialog.accept()
            }
        }
        onAccepted: if (!tagFilterField.inputMethodComposing) root.applyTagFilter(tagFilterField.text)
    }
    MallowConfirmDialog {
        id: backupDialog
        objectName: "notesBackupDialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("메모 파일 및 백업")
        message: qsTr("저장된 메모와 휴지통을 평문 JSON 파일로 내보냅니다. 미저장 초안은 포함하지 않습니다. 가져올 때 기존 메모는 덮어쓰지 않습니다. 백업은 안전한 장소에 보관하세요.")
        confirmationText: qsTr("백업 파일 저장")
        cancelText: qsTr("닫기")
        contentItem: ColumnLayout {
            spacing: 12
            MallowLabel {
                theme: root.theme
                text: backupDialog.message
                Layout.fillWidth: true
            }
            MallowButton {
                objectName: "importNotesBackup"
                theme: root.theme
                text: qsTr("백업에서 가져오기")
                Layout.fillWidth: true
                onClicked: {
                    backupDialog.close()
                    Qt.callLater(() => importDialog.open())
                }
            }
            MallowButton {
                objectName: "importNoteDocument"
                theme: root.theme
                text: qsTr("TXT·Markdown 가져오기")
                Layout.fillWidth: true
                onClicked: {
                    backupDialog.close()
                    Qt.callLater(() => importDocumentDialog.open())
                }
            }
        }
        onAccepted: Qt.callLater(() => exportDialog.open())
    }
    NativeDialogs.FileDialog {
        id: exportDialog
        title: qsTr("새 메모 백업 파일 저장")
        fileMode: NativeDialogs.FileDialog.SaveFile
        nameFilters: [qsTr("JSON 파일 (*.json)")]
        defaultSuffix: "json"
        onAccepted: root.exportBackup(selectedFile)
    }
    NativeDialogs.FileDialog {
        id: importDialog
        title: qsTr("복원할 메모 백업 선택")
        fileMode: NativeDialogs.FileDialog.OpenFile
        nameFilters: [qsTr("JSON 파일 (*.json)")]
        onAccepted: root.importBackup(selectedFile)
    }

    NativeDialogs.FileDialog {
        id: exportDocumentDialog
        property string targetId: ""
        property double targetRevision: 0
        title: qsTr("메모 파일 저장 (평문)")
        fileMode: NativeDialogs.FileDialog.SaveFile
        nameFilters: [qsTr("텍스트 (*.txt)"), qsTr("Markdown (*.md *.markdown)")]
        defaultSuffix: selectedNameFilter.index === 1 ? "md" : "txt"
        onAccepted: root.exportDocument(selectedFile, targetId, targetRevision)
    }
    NativeDialogs.FileDialog {
        id: importDocumentDialog
        title: qsTr("새 메모로 가져올 문서 선택")
        fileMode: NativeDialogs.FileDialog.OpenFile
        nameFilters: [qsTr("텍스트 및 Markdown (*.txt *.md *.markdown)")]
        onAccepted: root.importDocument(selectedFile)
    }

    Dialog {
        id: outlineDialog
        objectName: "noteOutlineDialog"
        parent: Overlay.overlay
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape
        anchors.centerIn: parent
        width: Math.min(480, parent.width - 24)
        height: Math.min(480, parent.height - 24)
        title: qsTr("문서 목차")
        property string documentSource: ""
        property string targetId: ""
        property double targetRevision: 0
        property var outlineResult: ({items: [], limited: false})
        property var chosen: null
        background: Rectangle {
            color: root.theme.card
            radius: root.theme.radius
            border.color: root.theme.tint
        }
        contentItem: ColumnLayout {
            spacing: 8
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: outlineDialog.outlineResult.items.length
                      ? qsTr("%1개 제목").arg(outlineDialog.outlineResult.items.length)
                          + (outlineDialog.outlineResult.limited ? qsTr(" · 일부만 표시") : "")
                      : outlineDialog.outlineResult.limited ? qsTr("본문이 목차 처리 한도를 초과했습니다.")
                          : qsTr("Markdown 제목이 없습니다. (# 또는 밑줄 형식)")
            }
            ListView {
                id: outlineList
                objectName: "noteOutlineList"
                Layout.fillWidth: true
                Layout.fillHeight: true
                model: outlineDialog.outlineResult.items
                clip: true
                spacing: 4
                keyNavigationEnabled: true
                activeFocusOnTab: true
                currentIndex: 0
                ScrollBar.vertical: ScrollBar {}
                function choose(index) {
                    if (index < 0 || index >= count) return
                    outlineDialog.chosen = outlineDialog.outlineResult.items[index]
                    outlineDialog.close()
                }
                Keys.onReturnPressed: choose(currentIndex)
                Keys.onEnterPressed: choose(currentIndex)
                delegate: MallowButton {
                    id: headingButton
                    required property var modelData
                    required property int index
                    objectName: "outlineHeading" + index
                    theme: root.theme
                    width: outlineList.width
                    text: qsTr("H%1 · %2").arg(modelData.level).arg(modelData.title)
                    Accessible.name: qsTr("제목 수준 %1: %2").arg(modelData.level).arg(modelData.title)
                    primary: ListView.isCurrentItem
                    onClicked: outlineList.choose(index)
                }
            }
            MallowButton {
                theme: root.theme
                text: qsTr("닫기")
                id: closeOutline
                objectName: "closeNoteOutline"
                Layout.fillWidth: true
                onClicked: outlineDialog.close()
            }
        }
        onOpened: {
            outlineList.currentIndex = outlineList.count ? 0 : -1
            if (outlineList.count) outlineList.forceActiveFocus()
            else closeOutline.forceActiveFocus()
        }
        onClosed: {
            const chosen = outlineDialog.chosen
            const source = outlineDialog.documentSource
            const targetId = outlineDialog.targetId
            const targetRevision = outlineDialog.targetRevision
            outlineDialog.documentSource = ""
            outlineDialog.chosen = null
            outlineDialog.outlineResult = {items: [], limited: false}
            Qt.callLater(() => {
                if (!root.noteArrangementReady) return
                if (!chosen || !root.jumpToHeading(chosen, source, targetId, targetRevision))
                    root.resumeNoteDetail()
            })
        }
    }
    Shortcut {
        sequence: "Ctrl+Shift+J"
        enabled: root.noteArrangementReady
        onActivated: root.toggleFocus()
    }
    Shortcut {
        sequence: "Ctrl+Shift+O"
        enabled: root.noteArrangementReady
        onActivated: root.openOutline()
    }
    Shortcut {
        sequences: [StandardKey.Save]
        enabled: !root.dialogOpen
        onActivated: {
            if (root.selected && !root.noteTrashed && (root.dirty || !root.noteId)) root.save()
        }
    }
    Shortcut {
        sequences: [StandardKey.New]
        enabled: !root.dialogOpen && root.host.notesAvailable
        onActivated: root.newNote()
    }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: !root.dialogOpen
        onActivated: root.findNotes()
    }
    Shortcut {
        sequence: "Ctrl+Shift+F"
        enabled: !root.dialogOpen && root.selected && !root.composing
        onActivated: root.openBodySearch()
    }

    Shortcut {
        sequences: [StandardKey.FindNext]
        enabled: !root.dialogOpen && root.selected && !root.previewOpen && root.bodySearchReady
            && !replaceField.inputMethodComposing && pane.detailSelected && root.bodyMatches.length > 0
        onActivated: root.stepBodyMatch(1)
    }
    Shortcut {
        sequences: [StandardKey.FindPrevious]
        enabled: !root.dialogOpen && root.selected && !root.previewOpen && root.bodySearchReady
            && !replaceField.inputMethodComposing && pane.detailSelected && root.bodyMatches.length > 0
        onActivated: root.stepBodyMatch(-1)
    }
    Shortcut {
        sequences: [StandardKey.Replace]
        enabled: !root.dialogOpen && root.selected && !root.noteTrashed && !root.composing
            && !bodySearchField.inputMethodComposing && !replaceField.inputMethodComposing
        onActivated: {
            root.openBodySearch()
            root.openReplace(true)
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "backToNotes"
                text: qsTr("뒤로")
                visible: !root.focusMode && pane.compact && pane.detailSelected
                onClicked: root.showNoteList()
            }
            MallowLabel {
                theme: root.theme
                heading: true
                text: root.focusMode ? qsTr("집중 모드") : qsTr("메모")
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                wrapMode: Text.NoWrap
                elide: Text.ElideRight
            }
            MallowButton {
                theme: root.theme
                objectName: "noteFocusMode"
                visible: root.noteDetailActive
                text: root.focusMode ? qsTr("집중 종료") : qsTr("집중")
                Accessible.name: root.focusMode ? qsTr("집중 모드 종료") : qsTr("집중 모드 시작")
                enabled: root.noteArrangementReady
                onClicked: root.toggleFocus()
            }
            MallowButton {
                theme: root.theme
                objectName: "newNote"
                visible: !root.focusMode
                text: qsTr("새 메모")
                primary: true
                // Match the kit's width estimate so the label is not elided.
                horizontalPadding: 12
                enabled: root.host.notesAvailable
                onClicked: root.newNote()
            }
        }
        MallowButton {
            theme: root.theme
            objectName: "openDraftRecovery"
            text: qsTr("복구할 초안이 있습니다")
            Accessible.name: qsTr("이전 실행의 미저장 초안 복구")
            visible: root.host.draftPending
            enabled: !root.dirty && !root.composing
            Layout.fillWidth: true
            onClicked: recoveryDialog.open()
        }
        MallowLabel {
            theme: root.theme
            objectName: "draftStatus"
            Layout.fillWidth: true
            text: root.host.draftPending && root.dirty ? qsTr("이전 복구본을 보존 중입니다. 현재 초안은 직접 저장하세요.")
                  : root.host.draftAvailable && root.dirty && root.composing ? qsTr("입력을 확정하면 복구용 초안을 보관합니다.")
                  : draftTimer.running ? qsTr("복구용 초안 보관 대기 중…")
                  : root.host.draftStatus
            visible: text.length > 0
            textFormat: Text.PlainText
        }
        MallowAdaptivePane {
            id: pane
            theme: root.theme
            detailOnly: root.focusMode
            Layout.fillWidth: true
            Layout.fillHeight: true
            navigation: [
                MallowCard {
                    theme: root.theme
                    anchors.fill: parent
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 8
                        MallowTabBar {
                            theme: root.theme
                            Layout.fillWidth: true
                            currentIndex: root.trashView ? 1 : 0
                            onCurrentIndexChanged: {
                                if (root.navigating) return
                                root.trashView = currentIndex === 1
                                root.refresh()
                                if (listMotion) listMotion.replay()
                            }
                            MallowTabButton { id: notesTabButton; theme: root.theme; text: qsTr("메모"); objectName: "notesTab" }
                            MallowTabButton { id: trashTabButton; theme: root.theme; text: qsTr("휴지통"); objectName: "trashTab" }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            MallowField {
                                id: searchField
                                theme: root.theme
                                placeholderText: qsTr("메모 검색")
                                Accessible.name: qsTr("메모 검색")
                                objectName: "noteSearch"
                                maximumLength: 120
                                Layout.fillWidth: true
                                onTextEdited: {
                                    if (text.length === 0) root.refresh()
                                    else searchDelay.restart()
                                }
                                onAccepted: if (!inputMethodComposing) root.refresh()
                                Keys.onEscapePressed: event => {
                                    if (inputMethodComposing || text.length === 0) {
                                        event.accepted = false
                                        return
                                    }
                                    root.clearSearch()
                                    event.accepted = true
                                }
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "clearNoteSearch"
                                text: qsTr("지우기")
                                Accessible.name: qsTr("검색어 지우기")
                                visible: searchField.text.length > 0
                                onClicked: root.clearSearch()
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            MallowButton {
                                theme: root.theme
                                objectName: "openTagFilter"
                                text: root.tagFilter.length ? qsTr("태그: %1").arg(root.tagFilter) : qsTr("모든 태그")
                                Accessible.name: qsTr("태그 필터: %1").arg(root.tagFilter || qsTr("모든 태그"))
                                Layout.fillWidth: true
                                enabled: root.host.notesAvailable
                                onClicked: {
                                    tagFilterField.text = root.tagFilter
                                    tagFilterDialog.open()
                                }
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "clearTagFilter"
                                visible: root.tagFilter.length > 0
                                text: qsTr("해제")
                                Accessible.name: qsTr("태그 필터 해제")
                                onClicked: root.applyTagFilter("")
                            }
                        }
                        MallowPageMotion {
                            id: listMotion
                            objectName: "notesListMotion"
                            theme: root.theme
                            // The adaptive slot already animates compact
                            // list/detail changes; this only replays the
                            // list for notes/trash switches.
                            presentationActive: pane.presentationActive && pane.navigationShown
                            active: pane.visible
                        }
                        MallowTabBar {
                            theme: root.theme
                            objectName: "notesSort"
                            Accessible.name: qsTr("메모 정렬")
                            Layout.fillWidth: true
                            currentIndex: root.sortModes.indexOf(root.sortMode)
                            onCurrentIndexChanged: {
                                const mode = root.sortModes[currentIndex]
                                if (!mode || mode === root.sortMode) return
                                root.sortMode = mode
                                root.refresh()
                            }
                            MallowTabButton {
                                theme: root.theme
                                objectName: "sortRecent"
                                text: qsTr("최근 수정")
                            }
                            MallowTabButton {
                                theme: root.theme
                                objectName: "sortOldest"
                                text: qsTr("오래된 순")
                            }
                            MallowTabButton {
                                theme: root.theme
                                objectName: "sortTitle"
                                text: qsTr("제목순")
                            }
                        }
                        ListView {
                            id: list
                            scale: listMotion.scale
                            opacity: listMotion.opacity
                            transformOrigin: Item.Top
                            transform: Translate { x: listMotion.x; y: listMotion.y }
                            objectName: "notesList"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            spacing: 4
                            model: root.entries
                            // Results belong to the previous query until refresh.
                            enabled: !searchDelay.running
                            ScrollBar.vertical: ScrollBar {}
                            delegate: MallowButton {
                                id: entry
                                required property var modelData
                                // Stored in nanoseconds; QML dates take milliseconds.
                                readonly property string updatedText:
                                    Qt.formatDateTime(new Date(modelData.updated / 1000000), "yyyy. M. d. HH:mm")
                                theme: root.theme
                                width: ListView.view.width
                                objectName: "note_" + modelData.id
                                readonly property bool pinned: !root.trashView && !!modelData.pinned
                                text: modelData.title.trim() || qsTr("제목 없음")
                                primary: root.selected && root.noteId === modelData.id
                                Accessible.description: (pinned ? qsTr("고정됨 · ") : "") + qsTr("수정 %1").arg(updatedText)
                                    + (modelData.tags ? qsTr(" · 태그: %1").arg(modelData.tags) : "")
                                onClicked: root.selectNote(modelData.id)
                                contentItem: ColumnLayout {
                                    spacing: 2
                                    transform: Translate { y: entry.paintedY }
                                    Text {
                                        objectName: "noteTitle_" + entry.modelData.id
                                        textFormat: Text.PlainText
                                        text: (entry.pinned ? qsTr("[고정] ") : "") + entry.text
                                        font: entry.font
                                        color: entry.contentInk
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                    Text {
                                        objectName: "noteDate_" + entry.modelData.id
                                        textFormat: Text.PlainText
                                        text: entry.updatedText + (entry.modelData.tags ? " · " + entry.modelData.tags : "")
                                        font.family: entry.font.family
                                        font.pixelSize: root.theme.caption
                                        color: entry.secondaryContentInk
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                }
                            }
                        }
                        MallowLabel {
                            theme: root.theme
                            Layout.fillWidth: true
                            objectName: "notesListStatus"
                            visible: searchDelay.running || root.listError.length > 0 || root.entries.length === 0
                            text: searchDelay.running ? qsTr("검색 중…")
                                  : root.listError.length > 0 ? root.listError
                                  : searchField.text.length > 0 || root.tagFilter.length > 0 ? qsTr("검색 결과가 없습니다.")
                                  : root.trashView ? qsTr("휴지통이 비어 있습니다.") : qsTr("메모가 없습니다.")
                        }
                        // An unsaved new note has no list row to return through.
                        MallowButton {
                            theme: root.theme
                            objectName: "resumeDraft"
                            visible: pane.compact && root.dirty
                            text: qsTr("편집 중인 메모로 돌아가기")
                            Layout.fillWidth: true
                            onClicked: root.resumeNoteDetail()
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            MallowButton {
                                theme: root.theme
                                text: qsTr("새로고침")
                                Accessible.name: qsTr("메모 목록 새로고침")
                                Layout.fillWidth: true
                                onClicked: root.refresh()
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "openNotesBackup"
                                text: qsTr("백업")
                                Accessible.name: qsTr("메모 백업 및 복원")
                                Layout.fillWidth: true
                                enabled: root.host.notesAvailable
                                onClicked: backupDialog.open()
                            }
                        }
                    }
                }
            ]
            detail: [
                MallowCard {
                    theme: root.theme
                    anchors.fill: parent
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 12
                        anchors.leftMargin: root.focusMode ? Math.max(12, (parent.width - 840) / 2) : 12
                        anchors.rightMargin: anchors.leftMargin
                        spacing: 8
                        MallowLabel {
                            theme: root.theme
                            text: qsTr("메모를 선택하거나 새 메모를 만드세요.")
                            Layout.fillWidth: true
                            visible: !root.selected
                        }
                        RowLayout {
                            visible: root.selected
                            Layout.fillWidth: true
                            spacing: 8
                            MallowField {
                                id: titleField
                                theme: root.theme
                                objectName: "noteTitle"
                                readOnly: root.noteTrashed
                                maximumLength: 120
                                placeholderText: qsTr("제목")
                                Accessible.name: qsTr("메모 제목")
                                Layout.fillWidth: true
                                Layout.minimumWidth: root.theme.target
                                onTextChanged: root.scheduleDraft()
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "toggleNotePreview"
                                text: root.previewOpen ? qsTr("편집 보기") : qsTr("미리보기")
                                Accessible.name: root.previewOpen ? qsTr("원문 편집기로 돌아가기") : qsTr("Markdown 미리보기")
                                enabled: !root.composing && !bodySearchField.inputMethodComposing
                                onClicked: root.previewOpen ? root.closePreview(true) : root.openPreview()
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "openNoteOutline"
                                text: qsTr("목차")
                                Accessible.name: qsTr("Markdown 문서 목차")
                                enabled: root.noteArrangementReady
                                onClicked: root.openOutline()
                            }
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "focusTools"
                            visible: root.selected && root.focusMode && !root.previewOpen && !root.bodySearchOpen
                            enabled: root.noteArrangementReady
                            text: root.focusTools ? qsTr("도구 숨기기") : qsTr("편집 도구")
                            Layout.fillWidth: true
                            onClicked: root.focusTools = !root.focusTools
                        }
                        RowLayout {
                            id: editTools
                            visible: root.selected && (!root.focusMode || root.focusTools)
                                && !root.bodySearchOpen && !root.previewOpen
                            Layout.fillWidth: true
                            spacing: 4
                            MallowButton {
                                theme: root.theme
                                objectName: "undoNoteBody"
                                text: editTools.width < 400 ? "↶" : qsTr("실행 취소")
                                Accessible.name: qsTr("본문 실행 취소")
                                enabled: !root.noteTrashed && !root.composing && editor.canUndo
                                Layout.fillWidth: true
                                Layout.preferredWidth: 48
                                onClicked: root.editBody(false)
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "redoNoteBody"
                                text: editTools.width < 400 ? "↷" : qsTr("다시 실행")
                                Accessible.name: qsTr("본문 다시 실행")
                                enabled: !root.noteTrashed && !root.composing && editor.canRedo
                                Layout.fillWidth: true
                                Layout.preferredWidth: 48
                                onClicked: root.editBody(true)
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "openBodySearch"
                                text: qsTr("찾기")
                                Accessible.name: qsTr("현재 메모 본문 찾기")
                                enabled: !root.composing
                                Layout.fillWidth: true
                                Layout.preferredWidth: 48
                                onClicked: root.openBodySearch()
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "openNoteFormat"
                                text: qsTr("서식")
                                Accessible.name: qsTr("Markdown 서식 도구")
                                enabled: !root.noteTrashed && !root.composing
                                Layout.fillWidth: true
                                Layout.preferredWidth: 48
                                onClicked: root.beginFormat()
                            }
                        }
                        RowLayout {
                            visible: root.selected && root.bodySearchOpen && !root.previewOpen
                            Layout.fillWidth: true
                            spacing: 4
                            MallowField {
                                id: bodySearchField
                                objectName: "bodySearchField"
                                theme: root.theme
                                Layout.fillWidth: true
                                Layout.preferredWidth: 96
                                maximumLength: 120
                                placeholderText: qsTr("본문 찾기")
                                Accessible.name: root.bodyIgnoreCase ? qsTr("본문 검색어 (대소문자 무시)") : qsTr("본문 검색어 (대소문자 구분)")
                                onTextChanged: {
                                    if (!inputMethodComposing) root.rebuildBodyMatches(true)
                                }
                                onInputMethodComposingChanged: {
                                    if (!inputMethodComposing) root.rebuildBodyMatches(true)
                                }
                                onAccepted: if (!inputMethodComposing) root.stepBodyMatch(1)
                                Keys.onEscapePressed: event => {
                                    if (inputMethodComposing) {
                                        event.accepted = false
                                        return
                                    }
                                    root.closeBodySearch(true)
                                    event.accepted = true
                                }
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "previousBodyMatch"
                                text: "↑"
                                Accessible.name: qsTr("이전 검색 결과 (Shift+F3)")
                                enabled: root.bodySearchReady && root.bodyMatches.length > 0
                                Layout.preferredWidth: 48
                                onClicked: root.stepBodyMatch(-1)
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "nextBodyMatch"
                                text: "↓"
                                Accessible.name: qsTr("다음 검색 결과 (F3)")
                                enabled: root.bodySearchReady && root.bodyMatches.length > 0
                                Layout.preferredWidth: 48
                                onClicked: root.stepBodyMatch(1)
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "closeBodySearch"
                                text: "×"
                                Accessible.name: qsTr("본문 검색 닫기")
                                enabled: !bodySearchField.inputMethodComposing && !root.composing
                                Layout.preferredWidth: 48
                                onClicked: root.closeBodySearch(true)
                            }
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "bodyIgnoreCase"
                            visible: root.selected && root.bodySearchOpen && !root.previewOpen
                            Layout.fillWidth: true
                            text: qsTr("대소문자 무시")
                            checkable: true
                            checked: root.bodyIgnoreCase
                            enabled: root.bodySearchReady && !root.dialogOpen && !replaceField.inputMethodComposing
                            onClicked: root.bodyIgnoreCase = checked
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "toggleBodyReplace"
                            visible: root.selected && !root.noteTrashed && root.bodySearchOpen && !root.previewOpen
                            Layout.fillWidth: true
                            text: root.replaceOpen ? qsTr("바꾸기 닫기") : qsTr("바꾸기")
                            Accessible.name: root.replaceOpen ? qsTr("바꾸기 닫기") : qsTr("바꾸기 (Ctrl+H)")
                            enabled: !root.composing && !bodySearchField.inputMethodComposing && !replaceField.inputMethodComposing
                            onClicked: {
                                if (root.replaceOpen) {
                                    bodySearchField.forceActiveFocus()
                                    root.closeReplace()
                                } else root.openReplace()
                            }
                        }
                        ColumnLayout {
                            visible: root.selected && !root.noteTrashed && root.bodySearchOpen && root.replaceOpen && !root.previewOpen
                            Layout.fillWidth: true
                            spacing: 4
                            MallowField {
                                id: replaceField
                                objectName: "bodyReplaceField"
                                theme: root.theme
                                Layout.fillWidth: true
                                placeholderText: qsTr("바꿀 내용 (빈칸은 삭제)")
                                Accessible.name: qsTr("바꿀 내용, 빈칸은 일치 항목 삭제")
                                onAccepted: if (root.replaceReady) root.replaceCurrent()
                                Keys.onEscapePressed: event => {
                                    if (inputMethodComposing) { event.accepted = false; return }
                                    bodySearchField.forceActiveFocus()
                                    root.closeReplace()
                                    event.accepted = true
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                MallowButton {
                                    theme: root.theme
                                    objectName: "replaceBodyCurrent"
                                    text: qsTr("하나 바꾸기")
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 48
                                    enabled: root.canReplaceCurrent
                                    onClicked: root.replaceCurrent()
                                }
                                MallowButton {
                                    theme: root.theme
                                    objectName: "replaceBodyAll"
                                    text: qsTr("모두 바꾸기")
                                    Accessible.name: qsTr("일치 항목 %1개 모두 바꾸기").arg(root.bodyMatches.length)
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 48
                                    enabled: root.replaceReady
                                    onClicked: root.askReplaceAll()
                                }
                            }
                        }
                        MallowLabel {
                            theme: root.theme
                            objectName: "bodySearchStatus"
                            visible: root.selected && root.bodySearchOpen && !root.previewOpen
                            Layout.fillWidth: true
                            text: bodySearchField.inputMethodComposing ? qsTr("입력 중…")
                                  : !bodySearchField.text.length ? (root.bodyIgnoreCase ? qsTr("대소문자를 구분하지 않고 찾습니다.") : qsTr("대소문자를 구분하여 찾습니다."))
                                  : !root.bodyMatches.length ? qsTr("검색 결과가 없습니다.")
                                  : root.activeBodyMatch < 0 ? qsTr("%1개 일치").arg(root.bodyMatches.length)
                                  : qsTr("%1 / %2개").arg(root.activeBodyMatch + 1).arg(root.bodyMatches.length)
                        }
                        MallowLabel {
                            theme: root.theme
                            visible: root.selected && root.previewOpen
                            Layout.fillWidth: true
                            text: qsTr("Markdown 미리보기 · 링크와 이미지는 비활성화됩니다.")
                        }
                        ScrollView {
                            visible: root.selected && root.previewOpen
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            contentWidth: availableWidth
                            clip: true
                            MallowTextArea {
                                id: previewText
                                theme: root.theme
                                objectName: "notePreview"
                                readOnly: true
                                textFormat: TextEdit.RichText
                                text: root.previewHtml
                                placeholderText: qsTr("표시할 본문이 없습니다.")
                                Accessible.name: qsTr("Markdown 읽기 전용 미리보기")
                                Keys.onEscapePressed: root.closePreview(true)
                            }
                        }
                        ScrollView {
                            id: editorViewport
                            objectName: "noteEditorViewport"
                            visible: root.selected && !root.previewOpen
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            contentWidth: availableWidth
                            clip: true
                            MallowTextArea {
                                id: editor
                                theme: root.theme
                                objectName: "noteBody"
                                readOnly: root.noteTrashed
                                placeholderText: qsTr("여기에 기록하세요")
                                Accessible.name: qsTr("메모 본문")
                                persistentSelection: true
                                onTextChanged: {
                                    root.rebuildBodyMatches(false)
                                    root.scheduleDraft()
                                }
                                Keys.onEscapePressed: event => {
                                    if (!root.bodySearchOpen && root.focusMode && root.noteArrangementReady) {
                                        root.toggleFocus()
                                        event.accepted = true
                                        return
                                    }
                                    if (!root.bodySearchOpen || inputMethodComposing) {
                                        event.accepted = false
                                        return
                                    }
                                    root.closeBodySearch(true)
                                    event.accepted = true
                                }
                            }
                        }
                        RowLayout {
                            visible: root.selected
                            Layout.fillWidth: true
                            spacing: 4
                            MallowLabel {
                                theme: root.theme
                                Layout.fillWidth: true
                                objectName: "noteState"
                                text: root.dirty ? qsTr("저장하지 않은 변경")
                                      : root.noteTrashed ? qsTr("휴지통의 메모")
                                      : root.noteId ? qsTr("저장됨") : qsTr("아직 저장하지 않은 새 메모")
                            }
                            MallowLabel {
                                theme: root.theme
                                objectName: "bodyCharacterCount"
                                font.pixelSize: root.theme.caption
                                text: root.bodyCharacterCount > 65536
                                    ? qsTr("%1자 · 한도 초과").arg(root.bodyCharacterCount)
                                    : qsTr("%1 / 65536자").arg(root.bodyCharacterCount)
                                Accessible.name: qsTr("본문 글자 수: %1자, 최대 65536자").arg(root.bodyCharacterCount)
                            }
                        }
                        RowLayout {
                            visible: root.selected && !root.noteTrashed
                            Layout.fillWidth: true
                            MallowButton {
                                theme: root.theme
                                objectName: "discardNote"
                                text: qsTr("변경 취소")
                                enabled: root.dirty && !root.composing
                                Layout.fillWidth: true
                                onClicked: root.discard()
                            }
                            MallowButton {
                                theme: root.theme
                                objectName: "saveNote"
                                text: qsTr("저장")
                                primary: true
                                enabled: root.host.notesAvailable && !root.composing && (root.dirty || !root.noteId)
                                Layout.fillWidth: true
                                onClicked: root.save()
                            }
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "saveCopy"
                            visible: root.selected && !root.noteTrashed && root.noteId.length > 0 && root.dirty
                            enabled: root.host.notesAvailable && !root.composing
                            text: qsTr("복사본으로 저장")
                            Layout.fillWidth: true
                            onClicked: root.save(true)
                        }
                        RowLayout {
                            visible: root.selected && root.noteId.length > 0 && (!root.focusMode || root.noteTrashed)
                            Layout.fillWidth: true
                            spacing: 8
                            MallowLabel {
                                id: noteMetadata
                                theme: root.theme
                                visible: text.length > 0
                                Layout.fillWidth: true
                                text: (!root.noteTrashed && root.notePinned ? qsTr("고정됨") : "")
                                    + (!root.noteTrashed && root.notePinned && root.noteTags.length ? " · " : "")
                                    + (root.noteTags.length ? qsTr("태그: %1").arg(root.noteTags) : "")
                                color: root.theme.muted
                                font.pixelSize: root.theme.caption
                                wrapMode: Text.NoWrap
                                elide: Text.ElideRight
                                Accessible.name: text
                            }
                            MallowButton {
                                id: manageNote
                                objectName: "manageNote"
                                theme: root.theme
                                text: qsTr("메모 관리")
                                Accessible.name: qsTr("태그, 고정, 내보내기 및 휴지통 관리")
                                enabled: !root.composing
                                Layout.fillWidth: !noteMetadata.visible
                                onClicked: {
                                    managementDialog.targetId = root.noteId
                                    managementDialog.targetRevision = root.revision
                                    managementDialog.pendingAction = ""
                                    managementDialog.open()
                                }
                            }
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "restoreNote"
                            visible: root.selected && root.noteTrashed
                            text: qsTr("복원")
                            Layout.fillWidth: true
                            onClicked: root.setTrash(false)
                        }
                    }
                }
            ]
        }
        MallowLabel {
            theme: root.theme
            objectName: "noteStatus"
            Layout.fillWidth: true
            text: root.statusText
            textFormat: Text.PlainText
            visible: text.length > 0
        }
    }
}
