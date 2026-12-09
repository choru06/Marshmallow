pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "templates" as Templates
import "TasksLogic.js" as Logic
import "ListSync.js" as ListSync

ColumnLayout {
    id: widget
    required property var theme
    readonly property alias state: tasks
    property string pendingAdd: ""
    property string editId: ""
    property string editOriginal: ""
    property string addDraft: ""
    property string pendingEditText: ""
    readonly property bool submitting: pendingAdd !== "" || pendingEditText !== ""
    property string submittedDraft: ""
    // The committed part of the field when it was submitted; the input method
    // may drop or commit the hand-added syllable while the field is read-only.
    property string submittedBase: ""
    property string submissionMessage: ""
    // Only the full task page opts in; desktop cards keep their own editors.
    property string draftKey: ""
    property string claimedDraftKey: ""
    property int draftOwner: 0
    property bool draftReady: false
    readonly property var draftSnapshot: {
        if (!draftReady || !entry) return null;
        let text = draftText().slice(0, tasks.textLimit);
        const last = text.charCodeAt(text.length - 1);
        if (last >= 0xd800 && last <= 0xdbff) text = text.slice(0, -1);
        if (!text && !editId && !addDraft && !submitting) return null;
        return {text:text, editId:editId, editOriginal:editOriginal, addDraft:addDraft,
            pendingAdd:pendingAdd, pendingEditText:pendingEditText,
            submittedDraft:submittedDraft, submittedBase:submittedBase};
    }
    onDraftSnapshotChanged: {
        if (draftReady && draftOwner)
            theme.checkpointTaskEditor(claimedDraftKey, draftOwner, draftSnapshot);
    }
    Component.onCompleted: {
        syncRows();
        if (!draftKey || typeof theme.claimTaskEditor !== "function") return;
        claimedDraftKey = draftKey;
        const record = theme.claimTaskEditor(claimedDraftKey);
        if (!record) return;
        draftOwner = record.owner;
        const saved = record.draft;
        if (saved) {
            editId = saved.editId;
            editOriginal = saved.editOriginal;
            addDraft = saved.addDraft;
            pendingAdd = saved.pendingAdd;
            pendingEditText = saved.pendingEditText;
            submittedDraft = saved.submittedDraft;
            submittedBase = saved.submittedBase;
            entry.text = saved.text;
            // A write may have completed while there was no editor. Resolve
            // by the original stable ID/text, never by submitting again.
            submissionMessage = submitting ? "" : "작성하던 내용을 되살렸습니다.";
            resolveSubmission();
        }
        draftReady = true;
        theme.checkpointTaskEditor(claimedDraftKey, draftOwner, draftSnapshot);
    }
    // Explicit ordering uses the full list and replaces the two row actions.
    property bool ordering: false
    property var pendingMove: null
    readonly property bool canOrder: rowLimit === 0 && !searchOpen
        && (tasks.showCompleted || tasks.completedCount === 0) && tasks.items.length > 1
        && tasks.writable && !submitting && !editId && !pendingClear.length
        && !(clearBar && clearBar.confirming)
    onCanOrderChanged: if (!canOrder && ordering) closeOrder(false)
    function closeOrder(restoreFocus) {
        ordering = false;
        if (restoreFocus) {
            if (orderToggle.visible && orderToggle.enabled) orderToggle.forceActiveFocus(Qt.TabFocusReason);
            else entry.forceActiveFocus(Qt.TabFocusReason);
        }
    }
    function moveRow(id, direction, neighborId) {
        if (!ordering || !canOrder || pendingMove || tasks.saving) return;
        submissionMessage = "";
        if (!tasks.moveTask(id, direction, neighborId)) return;
        pendingMove = {id:id, direction:direction, neighborId:neighborId};
        Qt.callLater(() => {
            if (widget.ordering && widget.visible) widget.focusTask(id);
            widget.resolveMove();
        });
    }
    function resolveMove() {
        if (!pendingMove || tasks.saving) return;
        const move = pendingMove;
        pendingMove = null;
        submissionMessage = Logic.moveConfirmed(tasks.savedItems, move.id, move.direction, move.neighborId)
            ? "할 일 순서를 저장했습니다." : "할 일 순서를 저장하지 못했거나 다른 화면에서 바뀌었습니다. 다시 확인하세요.";
    }
    property var clearTarget: []
    property var pendingClear: []
    property string bulkAction: "delete"
    property string pendingBulkAction: "delete"
    readonly property string completedSignature: JSON.stringify(tasks.completedSnapshot())
    readonly property bool canClear: rowLimit === 0 && !searchOpen && tasks.writable && !submitting
        && editId === "" && !ordering && !pendingMove && pendingClear.length === 0 && tasks.completedCount > 0
    onCompletedSignatureChanged: checkClearConfirmation()
    onCanClearChanged: checkClearConfirmation()
    onVisibleChanged: if (!visible) {
        if (clearBar && clearBar.confirming) clearBar.cancelConfirmation(false);
        if (searchOpen) closeSearch(false);
        if (ordering) closeOrder(false);
    }
    function checkClearConfirmation() {
        if (clearBar && clearBar.confirming && (!canClear || !tasks.sameCompleted(clearTarget)))
            clearBar.cancelConfirmation(false);
    }
    function askClear(action) {
        if (!canClear || !visible || clearBar.confirming) return;
        bulkAction = action === "reopen" ? "reopen" : "delete";
        clearTarget = tasks.completedSnapshot();
        clearBar.ask(bulkAction === "reopen" ? reopenButton : clearButton);
    }
    function acceptClear() {
        const snapshot = clearTarget;
        const action = bulkAction;
        const restoreFocus = clearButton.activeFocus || reopenButton.activeFocus;
        clearTarget = [];
        bulkAction = "delete";
        if (!visible || !canClear || !(action === "reopen" ? tasks.reopenCompleted(snapshot) : tasks.clearCompleted(snapshot))) return;
        pendingBulkAction = action;
        pendingClear = snapshot;
        submissionMessage = "";
        if (restoreFocus || !clearButton.visible) {
            if (action === "reopen") Qt.callLater(() => { if (widget.visible) widget.focusTask(snapshot[0].id); });
            else entry.forceActiveFocus(Qt.TabFocusReason);
        }
        Qt.callLater(widget.resolveClear);
    }
    function resolveClear() {
        if (!pendingClear.length || tasks.saving) return;
        const reopen = pendingBulkAction === "reopen";
        const saved = reopen ? Logic.reopenConfirmed(tasks.savedItems, pendingClear)
            : pendingClear.every(target => !tasks.savedItems.some(item => item.id === target.id));
        const count = pendingClear.length;
        pendingClear = [];
        pendingBulkAction = "delete";
        submissionMessage = saved ? (reopen ? "할 일 " + count + "개를 다시 진행 중으로 바꿨습니다."
            : "완료한 할 일 " + count + "개를 정리했습니다.")
            : "완료한 할 일을 저장하지 못했습니다. 다시 시도하세요.";
    }
    // Recently deleted tasks (newest last, up to five), offered back for a few
    // seconds after the last deletion. undoItem is the one the button restores next.
    property var undoStack: []
    property string pendingUndo: ""
    property bool pendingUndoFocus: false
    readonly property bool undoPresentation: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool canUndo: undoPresentation && tasks.writable && !tasks.saving
        && !pendingUndo && undoStack.length > 0
    readonly property var undoItem: undoStack.length ? undoStack[undoStack.length - 1].item : null
    readonly property bool undoHeld: undoPresentation && undoButton
        && (undoButton.pressed || undoButton.hovered || undoButton.activeFocus)
    readonly property bool undoBusy: tasks.saving || pendingUndo !== ""
    property double undoGeneration: 0
    function undoIntent() {
        return undoItem && canUndo ? {generation: undoGeneration, id: undoItem.id} : null;
    }
    function undoIntentValid(expected) {
        return canUndo && !!undoItem && !!expected
            && expected.generation === undoGeneration && expected.id === undoItem.id;
    }
    function refreshUndoWindow() {
        if (!undoWindow) return;
        undoWindow.stop();
        if (undoStack.length && !undoHeld && !undoBusy) undoWindow.start();
    }
    function expireUndo() {
        if (!undoHeld && !undoBusy) undoStack = [];
    }
    onUndoStackChanged: { undoGeneration += 1; refreshUndoWindow(); }
    onCanUndoChanged: undoGeneration += 1
    onUndoHeldChanged: refreshUndoWindow()
    onUndoBusyChanged: refreshUndoWindow()
    // 0 lists every task; a desktop card shows the first few and links to the page.
    property int rowLimit: 0
    property bool searchOpen: false
    readonly property bool searching: searchOpen && Logic.searchTerms(taskSearch.text).length > 0
    readonly property var taskSearchIndex: rowLimit === 0 && searchOpen
        ? Logic.buildTaskSearchIndex(tasks.visibleItems) : null
    readonly property var shownItems: rowLimit > 0 ? tasks.visibleItems.slice(0, rowLimit)
        : searchOpen ? Logic.searchIndexedTasks(taskSearchIndex, taskSearch.text) : tasks.visibleItems
    readonly property int moreCount: rowLimit > 0 ? tasks.visibleItems.length - shownItems.length : 0
    ListModel { id: taskRows }
    // Shared settings updates and search change the view, not the identity
    // of surviving task controls. Update just the changed roles and keys.
    function syncRows() {
        if (!taskRows || !Array.isArray(shownItems)) return;
        const values = Object.create(null);
        const keys = [];
        for (const item of shownItems) {
            keys.push(item.id);
            values[item.id] = {taskLabel: item.text, taskDone: item.done === true};
        }
        ListSync.syncKeyed(taskRows, "taskId", keys, values);
    }
    onShownItemsChanged: syncRows()
    onRowLimitChanged: if (rowLimit > 0 && searchOpen) closeSearch(false)
    function openSearch() {
        if (rowLimit !== 0) return;
        if (ordering) closeOrder(false);
        searchOpen = true;
        taskSearch.forceActiveFocus(Qt.TabFocusReason);
    }
    function clearSearch() {
        if (taskSearch.inputMethodComposing && taskSearch.activeFocus) Qt.inputMethod.reset();
        taskSearch.clear();
        taskSearch.forceActiveFocus(Qt.TabFocusReason);
    }
    function closeSearch(restoreFocus) {
        if (taskSearch.inputMethodComposing && taskSearch.activeFocus) Qt.inputMethod.reset();
        searchOpen = false;
        taskSearch.clear();
        if (restoreFocus) {
            if (searchToggle.visible) searchToggle.forceActiveFocus(Qt.TabFocusReason);
            else entry.forceActiveFocus(Qt.TabFocusReason);
        }
    }
    readonly property var progress: Logic.progress(tasks.items)
    readonly property var savedProgress: Logic.progress(tasks.savedItems)
    // The list stays responsive using the queued snapshot, but a filled
    // progress track and its final check must describe the durable snapshot.
    readonly property bool progressPending: progress.done !== savedProgress.done
        || progress.total !== savedProgress.total
    readonly property bool allTasksConfirmed: !progressPending && savedProgress.total > 0
        && savedProgress.done === savedProgress.total
    MotionStyle {
        id: taskMotion
        theme: widget.theme
        channel: "controls"
        onSignatureChanged: if (progressFill) progressFill.snap()
    }
    signal showAllRequested()
    spacing: 10
    Timer {
        id: undoWindow
        interval: 6000
        onTriggered: widget.expireUndo()
    }
    TasksState { id: tasks; theme: widget.theme }

    // The draft as shown: committed text plus a syllable still being composed.
    function draftText() {
        if (!entry.inputMethodComposing || entry.preeditText === "") return entry.text;
        const at = Math.max(0, Math.min(entry.cursorPosition, entry.text.length));
        return entry.text.slice(0, at) + entry.preeditText + entry.text.slice(at);
    }
    // Reuse the existing field without discarding a half-written new task.
    function beginEdit(id, expected) {
        if (submitting || editId || !tasks.writable) return;
        if (entry.inputMethodComposing && entry.activeFocus) Qt.inputMethod.commit();
        if (entry.inputMethodComposing) {
            submissionMessage = "입력 중인 글자를 먼저 확정하세요.";
            return;
        }
        const item = Logic.taskActionItem(tasks.currentItems(), id, expected, "edit");
        if (!item) {
            submissionMessage = "할 일이 바뀌었습니다. 다시 확인하세요.";
            return;
        }
        addDraft = entry.text;
        editOriginal = item.text;
        editId = id;
        entry.text = item.text;
        submissionMessage = "";
        tasks.message = "";
        entry.forceActiveFocus(Qt.TabFocusReason);
        entry.selectAll();
    }
    function finishEdit(restoreFocus, message) {
        const id = editId;
        // If the user already moved to another control, don't steal focus on
        // asynchronous save completion.
        const focused = restoreFocus && (entry.activeFocus || submitButton.activeFocus || cancelEditButton.activeFocus);
        pendingEditText = "";
        editId = "";
        editOriginal = "";
        entry.text = addDraft;
        addDraft = "";
        tasks.message = "";
        submissionMessage = message;
        if (focused) {
            for (let index = 0; index < rows.count; index++) {
                const row = rows.itemAt(index);
                if (row && row.taskId === id && row.focusEdit()) return;
            }
            entry.forceActiveFocus(Qt.TabFocusReason);
        }
    }
    Keys.onEscapePressed: event => {
        if (entry.inputMethodComposing) { event.accepted = false; return; }
        if (ordering) { closeOrder(true); event.accepted = true; return; }
        if (!editId) { event.accepted = false; return; }
        // A save already accepted by Config cannot be cancelled here.
        if (!pendingEditText) finishEdit(true, "");
    }
    function submit() {
        if (submitting) return;
        submissionMessage = "";
        // Validate the visible preedit before committing: Qt's maximumLength
        // may otherwise cut a composed character or suffix at the boundary.
        if (!tasks.validateText(draftText())) return;
        // Tapping "추가" does not move the keyboard focus, so the input method
        // may still hold the last Korean syllable. Commit it first, and if it
        // stays composing, add what is shown rather than drop the syllable.
        if (entry.inputMethodComposing && entry.activeFocus) Qt.inputMethod.commit();
        const draft = draftText();
        if (!tasks.validateText(draft)) return;
        if (editId) {
            submissionMessage = "";
            if (!tasks.rename(editId, editOriginal, draft)) return;
            pendingEditText = draft.trim();
            Qt.callLater(widget.resolveSubmission);
            return;
        }
        const id = tasks.add(draft);
        if (!id) return;
        pendingAdd = id;
        submittedDraft = draft;
        submittedBase = entry.text;
        submissionMessage = "";
        // A synchronous FileView can already have saved when add() returns.
        Qt.callLater(widget.resolveSubmission);
    }
    function resolveSubmission() {
        if (pendingEditText) {
            const saved = tasks.savedItems.find(item => item.id === editId);
            if (saved && saved.text === pendingEditText) {
                finishEdit(true, "할 일을 수정했습니다.");
            } else if (!tasks.saving) {
                pendingEditText = "";
                submissionMessage = "할 일을 저장하지 못했습니다. 입력한 내용을 보관했습니다. 다시 저장하세요.";
            }
            return;
        }
        if (!pendingAdd) return;
        if (tasks.savedItems.some(item => item.id === pendingAdd)) {
            // Clear only what was submitted; clear() also cancels a pre-edit.
            if (draftText() === submittedDraft || entry.text === submittedBase) entry.clear();
            pendingAdd = "";
            submittedDraft = "";
            submittedBase = "";
        } else if (!tasks.saving) {
            // Keep the original draft if saving fails; a queued row is not yet
            // a durable task, and the user must be able to retry without retyping.
            submissionMessage = "할 일을 저장하지 못했습니다. 입력한 내용을 보관했습니다.";
            pendingAdd = "";
            submittedDraft = "";
            submittedBase = "";
        }
    }
    function undoRemove(expected) {
        if (!undoIntentValid(expected === undefined ? undoIntent() : expected)) return false;
        const last = undoStack[undoStack.length - 1];
        // The task may already have returned through another screen.
        if (tasks.savedItems.some(item => item.id === last.item.id)) {
            resolveUndo();
            return;
        }
        submissionMessage = "";
        pendingUndoFocus = undoButton.activeFocus;
        if (pendingUndoFocus) entry.forceActiveFocus(Qt.TabFocusReason);
        pendingUndo = last.item.id;
        if (!tasks.restore(last.item, last.index, last.beforeId, last.afterId)) {
            pendingUndo = "";
            if (pendingUndoFocus && entry.activeFocus && undoButton.enabled)
                undoButton.forceActiveFocus(Qt.TabFocusReason);
            pendingUndoFocus = false;
            refreshUndoWindow();
            return;
        }
        Qt.callLater(widget.resolveUndo);
    }
    function resolveUndo() {
        if (tasks.saving) return;
        const id = pendingUndo;
        const restoreFocus = pendingUndoFocus && entry.activeFocus;
        pendingUndo = "";
        pendingUndoFocus = false;
        // Remove only records whose task is actually present in the durable
        // list: a failed deletion or a successful restoration needs no undo.
        const remaining = undoStack.filter(record => !tasks.savedItems.some(item => item.id === record.item.id));
        if (remaining.length !== undoStack.length) undoStack = remaining;
        if (id) {
            const restored = tasks.savedItems.some(item => item.id === id);
            submissionMessage = restored ? "삭제한 할 일을 되살렸습니다."
                : "할 일을 되살리지 못했습니다. 다시 시도하세요.";
            if (restoreFocus) {
                if (restored) focusTask(id);
                else if (undoButton.enabled) undoButton.forceActiveFocus(Qt.TabFocusReason);
            }
            refreshUndoWindow();
        } else if (!undoStack.length) refreshUndoWindow();
    }
    function focusTask(id) {
        for (let index = 0; index < rows.count; index++) {
            const row = rows.itemAt(index);
            if (row && row.taskId === id) { row.focusAction(); return; }
        }
        if (searchOpen) taskSearch.forceActiveFocus(Qt.TabFocusReason);
        else entry.forceActiveFocus(Qt.TabFocusReason);
    }
    // Arrow keys, Home and End move between rows; F2 or Enter edits and
    // Delete removes through the row's own buttons, so their rules apply.
    function rowKey(index, event) {
        if (ordering && (event.modifiers & ~Qt.KeypadModifier) === Qt.ControlModifier
                && (event.key === Qt.Key_Up || event.key === Qt.Key_Down)) {
            event.accepted = true;
            const row = rows.itemAt(index);
            if (row && !event.isAutoRepeat) row.requestMove(event.key === Qt.Key_Up ? -1 : 1);
            return;
        }
        const action = Logic.rowKeyAction(event.key, event.modifiers);
        if (!action) return;
        event.accepted = true;
        const row = rows.itemAt(index);
        if (!row) return;
        if (action === "edit") { if (!event.isAutoRepeat) row.requestEdit(); return; }
        if (action === "remove") { if (!event.isAutoRepeat) row.requestRemove(); return; }
        const target = rows.itemAt(Logic.focusIndex(action, index, rows.count));
        if (target) target.focusAction();
    }
    function changeTask(id, remove, expected) {
        const visible = shownItems;
        const at = visible.findIndex(item => item.id === id);
        if (at < 0) return;
        const next = visible[at + 1] || visible[at - 1];
        const all = tasks.currentItems();
        const item = Logic.taskActionItem(all, id, expected, remove ? "remove" : "toggle");
        if (!item) {
            submissionMessage = "할 일이 바뀌었습니다. 다시 확인하세요.";
            return;
        }
        const removed = remove ? item : null;
        const removedIndex = remove ? all.indexOf(item) : -1;
        // Capture neighbours from the full list before the mutation, not
        // from the current filtered rows or the post-save settings snapshot.
        const record = removed ? {item: removed, index: removedIndex,
            beforeId: removedIndex > 0 ? all[removedIndex - 1].id : "",
            afterId: removedIndex + 1 < all.length ? all[removedIndex + 1].id : ""} : null;
        const accepted = remove ? tasks.remove(id, expected) : tasks.toggle(id, expected);
        if (accepted && record) {
            undoStack = undoStack.concat([record]).slice(-5);
            refreshUndoWindow();
            Qt.callLater(widget.resolveUndo);
        }
        if (accepted) Qt.callLater(() => {
            if (widget.visible) widget.focusTask(!remove && tasks.showCompleted ? id : next ? next.id : "");
        });
    }
    Connections {
        target: widget.theme
        ignoreUnknownSignals: true
        function onOptionsSaved(snapshot) { widget.resolveSubmission(); widget.resolveClear(); widget.resolveMove(); Qt.callLater(widget.resolveUndo); }
        function onOptionsSaveFailed() { widget.resolveSubmission(); widget.resolveClear(); widget.resolveMove(); Qt.callLater(widget.resolveUndo); }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        TextField {
            id: entry
            objectName: "taskEntry"
            Layout.fillWidth: true
            implicitHeight: 50
            maximumLength: tasks.textLimit
            readOnly: widget.submitting || !tasks.writable
            placeholderText: widget.editId ? "할 일 수정" : "새 할 일"
            Accessible.name: widget.editId ? "할 일 수정, 최대 160자" : "새 할 일, 최대 160자"
            selectByMouse: true
            color: widget.theme.ink
            placeholderTextColor: widget.theme.secondary
            selectionColor: widget.theme.berry
            selectedTextColor: widget.theme.paper
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.control
            leftPadding: 12
            rightPadding: 12
            onAccepted: widget.submit()
            onTextEdited: {
                widget.submissionMessage = "";
                if (widget.editId) tasks.message = "";
            }
            background: Rectangle {
                radius: Math.min(14, widget.theme.radius)
                color: widget.theme.card
                border.width: entry.activeFocus ? 2 : 1
                border.color: entry.activeFocus ? widget.theme.berry : widget.theme.stroke
            }
        }
        TouchButton {
            id: submitButton
            objectName: "taskAdd"
            theme: widget.theme
            baseHeight: 50
            text: widget.editId ? "저장" : "추가"
            strong: true
            enabled: tasks.writable && !widget.submitting && widget.draftText().trim() !== ""
                && (widget.editId !== "" || tasks.items.length < tasks.limit)
            onClicked: {
                if (widget.editId) entry.forceActiveFocus(Qt.TabFocusReason);
                widget.submit();
            }
        }
        TouchButton {
            id: cancelEditButton
            objectName: "taskEditCancel"
            theme: widget.theme
            baseHeight: 50
            plain: true
            text: "취소"
            visible: widget.editId !== ""
            enabled: !widget.pendingEditText
            onClicked: widget.finishEdit(true, "")
        }
    }
    RowLayout {
        id: progressRow
        objectName: "tasksProgressRow"
        Layout.fillWidth: true
        visible: widget.progress.total > 0 || widget.savedProgress.total > 0
        spacing: 10
        Rectangle {
            id: progressTrack
            objectName: "tasksProgress"
            Layout.fillWidth: true
            Layout.minimumWidth: 48
            Layout.alignment: Qt.AlignVCenter
            implicitHeight: 6
            radius: height / 2
            color: widget.theme.tint
            Accessible.role: Accessible.ProgressBar
            Accessible.name: "할 일 진행 " + widget.savedProgress.done + "/" + widget.savedProgress.total + " 완료"
                + (widget.progressPending ? ", 변경 저장 중" : "")
            Rectangle {
                id: progressFill
                objectName: "tasksProgressFill"
                readonly property real targetRatio: widget.savedProgress.ratio
                property real displayedRatio: targetRatio
                property bool snapping: false
                function snap() {
                    snapping = true;
                    displayedRatio = Qt.binding(() => targetRatio);
                    snapping = false;
                }
                onVisibleChanged: if (!visible) snap()
                width: parent.width * displayedRatio
                height: parent.height
                radius: Math.min(width, height) / 2
                color: widget.theme.berry
                Behavior on displayedRatio {
                    enabled: taskMotion.spatial && progressFill.visible && !progressFill.snapping
                    // Never imply more completion than the committed target
                    // through a spring overshoot. Resize with the track.
                    NumberAnimation { duration: taskMotion.duration("settle"); easing.type: Easing.OutCubic }
                }
            }
        }
        Text {
            id: completionMark
            objectName: "tasksCompletionMark"
            visible: widget.allTasksConfirmed
            text: "✓"
            color: widget.theme.berry
            font.family: widget.theme.fontFamily
            font.weight: Font.Bold
            font.pixelSize: widget.theme.typeScale.caption + 2
            Accessible.ignored: true
        }
        Text {
            objectName: "tasksCount"
            text: widget.progressPending ? "저장 중 · " + widget.progress.done + "/" + widget.progress.total
                : Logic.progressLabel(widget.progress)
            textFormat: Text.PlainText
            Layout.maximumWidth: Math.max(0, progressRow.width - progressTrack.Layout.minimumWidth
                - progressRow.spacing - (completionMark.visible ? completionMark.implicitWidth + progressRow.spacing : 0))
            wrapMode: Text.Wrap
            color: widget.allTasksConfirmed ? widget.theme.berry : widget.theme.secondary
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.caption + 1
            font.features: ({"tnum": 1})
            Accessible.role: Accessible.StaticText
            Accessible.name: widget.allTasksConfirmed ? "모든 할 일 완료, " + text : text
        }
    }
    Segmented {
        objectName: "tasksFilter"
        theme: widget.theme
        Layout.fillWidth: true
        // Only meaningful once something is done.
        visible: tasks.completedCount > 0
        label: "할 일 표시"
        options: [[false, "진행 중"], [true, "전체"]]
        current: tasks.showCompleted
        enabled: tasks.writable
        onChosen: value => widget.theme.setOption("tasksShowCompleted", value)
    }
    RowLayout {
        Layout.fillWidth: true
        visible: widget.rowLimit === 0 && (tasks.items.length > 0 || widget.searchOpen)
        spacing: 8
        TouchButton {
            id: searchToggle
            objectName: "taskSearchToggle"
            theme: widget.theme
            plain: true
            Layout.fillWidth: !widget.searchOpen
            text: widget.searchOpen ? "검색 닫기" : "할 일 검색"
            onClicked: widget.searchOpen ? widget.closeSearch(true) : widget.openSearch()
        }
        TouchButton {
            id: orderToggle
            objectName: "taskOrderToggle"
            theme: widget.theme
            plain: !widget.ordering
            accent: widget.ordering
            Layout.fillWidth: true
            baseHeight: 48
            visible: widget.canOrder || widget.ordering
            text: widget.ordering ? "순서 변경 끝" : "순서 변경"
            Accessible.checkable: true
            Accessible.checked: widget.ordering
            enabled: widget.ordering || (widget.canOrder && !widget.pendingMove)
            onClicked: {
                if (widget.ordering) widget.closeOrder(true);
                else if (widget.canOrder) widget.ordering = true;
            }
        }
        Text {
            objectName: "taskSearchCount"
            visible: widget.searchOpen
            Layout.fillWidth: true
            text: widget.shownItems.length + "개"
            textFormat: Text.PlainText
            horizontalAlignment: Text.AlignRight
            color: widget.theme.secondary
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.caption + 1
            Accessible.name: "검색 결과 " + text
        }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: widget.rowLimit === 0 && widget.searchOpen
        spacing: 8
        ToolField {
            id: taskSearch
            objectName: "taskSearch"
            theme: widget.theme
            Layout.minimumWidth: 48
            maximumLength: 160
            label: "할 일 검색"
            placeholderText: "할 일 검색"
            Keys.onEscapePressed: event => {
                if (inputMethodComposing) { event.accepted = false; return; }
                if (text.length) widget.clearSearch();
                else widget.closeSearch(true);
                event.accepted = true;
            }
            Keys.onDownPressed: event => {
                if (inputMethodComposing || !rows.count) { event.accepted = false; return; }
                const first = rows.itemAt(0);
                if (first) { first.focusAction(); event.accepted = true; }
            }
        }
        TouchButton {
            objectName: "taskSearchClear"
            theme: widget.theme
            symbol: "dismiss"
            label: "할 일 검색어 지우기"
            enabled: taskSearch.text.length > 0
            Layout.preferredWidth: 48
            onClicked: widget.clearSearch()
        }
    }
    Templates.InlineConfirmBar {
        id: clearBar
        objectName: "taskClearConfirmation"
        theme: widget.theme
        focusFallback: entry
        visible: widget.rowLimit === 0 && !widget.searchOpen && !widget.ordering && (tasks.completedCount > 0 || confirming)
        message: widget.bulkAction === "reopen"
            ? "완료한 할 일 " + widget.clearTarget.length + "개를 다시 진행 중으로 바꿉니다. 내용과 순서는 유지합니다."
            : "완료한 할 일 " + widget.clearTarget.length + "개를 삭제합니다. 진행 중인 할 일은 유지합니다. 되돌릴 수 없습니다."
        confirmText: widget.bulkAction === "reopen" ? "다시 진행" : "삭제"
        onConfirmed: widget.acceptClear()
        onCanceled: { widget.clearTarget = []; widget.bulkAction = "delete"; }
        TouchButton {
            id: reopenButton
            objectName: "taskReopenCompleted"
            theme: widget.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            baseHeight: 48
            plain: true
            text: "다시 진행"
            label: "완료한 할 일 " + tasks.completedCount + "개 다시 진행"
            enabled: widget.canClear
            onClicked: widget.askClear("reopen")
        }
        TouchButton {
            id: clearButton
            objectName: "taskClearCompleted"
            theme: widget.theme
            Layout.fillWidth: true
            baseHeight: 48
            plain: true
            Layout.preferredWidth: 1
            text: "완료 정리"
            label: "완료한 할 일 " + tasks.completedCount + "개 정리"
            enabled: widget.canClear
            onClicked: widget.askClear("delete")
        }
    }
    Repeater {
        id: rows
        model: taskRows
        RowLayout {
            id: taskRow
            required property string taskId
            required property string taskLabel
            required property bool taskDone
            required property int index
            objectName: "taskRow_" + taskId
            Layout.fillWidth: true
            spacing: 6
            function focusAction() { complete.forceActiveFocus(Qt.TabFocusReason); }
            function focusEdit() {
                if (!editButton.enabled) return false;
                editButton.forceActiveFocus(Qt.TabFocusReason);
                return true;
            }
            function actionTarget() { return Logic.taskActionTarget(taskId, taskLabel, taskDone); }
            function requestEdit() { if (editButton.visible && editButton.enabled) widget.beginEdit(taskId, actionTarget()); }
            function requestRemove() { if (removeButton.visible && removeButton.enabled) widget.changeTask(taskId, true, actionTarget()); }
            function neighborId(direction) {
                const neighbor = widget.shownItems[index + direction];
                return neighbor ? neighbor.id : "";
            }
            function requestMove(direction, expectedNeighbor) {
                const neighbor = expectedNeighbor === undefined ? neighborId(direction) : expectedNeighbor;
                if (neighbor) widget.moveRow(taskId, direction, neighbor);
            }
            Button {
                id: complete
                objectName: "taskToggle_" + taskRow.taskId
                Layout.fillWidth: true
                implicitHeight: Math.max(50, taskText.implicitHeight + 16)
                leftPadding: 10
                rightPadding: 10
                focusPolicy: Qt.StrongFocus
                enabled: tasks.writable
                Accessible.role: Accessible.CheckBox
                Accessible.name: taskRow.taskLabel
                Accessible.checkable: true
                Accessible.checked: taskRow.taskDone
                Accessible.description: (taskRow.taskDone ? "완료함" : "진행 중")
                    + (widget.ordering ? ". Ctrl+위 또는 아래 방향키로 순서 변경, Space 완료 전환"
                                       : ". Space 완료 전환, Enter 또는 F2 수정, Delete 삭제")
                Accessible.onToggleAction: complete.click()
                Keys.onPressed: event => widget.rowKey(taskRow.index, event)
                property var pressedTarget: undefined
                onPressed: pressedTarget = taskRow.actionTarget()
                onCanceled: pressedTarget = undefined
                onClicked: {
                    const target = pressedTarget === undefined ? taskRow.actionTarget() : pressedTarget;
                    pressedTarget = undefined;
                    widget.changeTask(taskRow.taskId, false, target);
                }
                background: PressSurface {
                    theme: widget.theme
                    pressed: complete.down
                    hovered: complete.hovered
                    keyboardFocus: complete.visualFocus
                    baseColor: widget.theme.card
                    curve: Math.min(16, widget.theme.radius)
                }
                contentItem: RowLayout {
                    spacing: 8
                    Rectangle {
                        Layout.preferredWidth: 24
                        Layout.preferredHeight: 24
                        radius: 7
                        color: taskRow.taskDone ? widget.theme.berry : "transparent"
                        border.width: taskRow.taskDone ? 0 : 2
                        border.color: widget.theme.secondary
                        Text {
                            id: checkmark
                            anchors.centerIn: parent
                            text: "✓"
                            visible: taskRow.taskDone
                            onVisibleChanged: {
                                if (!checkIn) return;
                                checkIn.stop();
                                scale = 1;
                                if (visible && taskMotion.spatial) checkIn.start();
                            }
                            Connections {
                                target: taskMotion
                                function onSignatureChanged() {
                                    checkIn.stop();
                                    checkmark.scale = 1;
                                }
                            }
                            NumberAnimation {
                                id: checkIn
                                target: checkmark; property: "scale"
                                from: 0.7; to: 1
                                duration: taskMotion.duration("settle")
                                easing.bezierCurve: taskMotion.bezierCurve("settle")
                            }
                            color: widget.theme.paper
                            font.family: widget.theme.fontFamily
                            font.pixelSize: 16
                            Accessible.ignored: true
                        }
                    }
                    Text {
                        id: taskText
                        Layout.fillWidth: true
                        text: taskRow.taskLabel
                        textFormat: Text.PlainText
                        color: taskRow.taskDone ? widget.theme.secondary : widget.theme.ink
                        font.family: widget.theme.fontFamily
                        font.pixelSize: widget.theme.typeScale.control
                        font.strikeout: taskRow.taskDone
                        // Two lines at most; the full text stays the accessible name.
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                        Accessible.ignored: true
                    }
                }
            }
            TouchButton {
                id: editButton
                objectName: "taskEdit_" + taskRow.taskId
                theme: widget.theme
                Layout.preferredWidth: 48
                Layout.alignment: Qt.AlignTop
                baseHeight: 50
                plain: true
                visible: !widget.ordering
                enabled: tasks.writable && !widget.submitting && widget.editId === ""
                symbol: "edit"
                label: taskRow.taskLabel + " 수정"
                property var pressedTarget: undefined
                onPressed: pressedTarget = taskRow.actionTarget()
                onCanceled: pressedTarget = undefined
                onClicked: {
                    const target = pressedTarget === undefined ? taskRow.actionTarget() : pressedTarget;
                    pressedTarget = undefined;
                    widget.beginEdit(taskRow.taskId, target);
                }
            }
            TouchButton {
                id: removeButton
                objectName: "taskDelete_" + taskRow.taskId
                theme: widget.theme
                Layout.preferredWidth: 48
                Layout.alignment: Qt.AlignTop
                baseHeight: 50
                plain: true
                visible: !widget.ordering
                enabled: tasks.writable && widget.editId !== taskRow.taskId
                symbol: "window-close"
                label: taskRow.taskLabel + " 삭제"
                property var pressedTarget: undefined
                onPressed: pressedTarget = taskRow.actionTarget()
                onCanceled: pressedTarget = undefined
                onClicked: {
                    const target = pressedTarget === undefined ? taskRow.actionTarget() : pressedTarget;
                    pressedTarget = undefined;
                    widget.changeTask(taskRow.taskId, true, target);
                }
            }
            TouchButton {
                objectName: "taskMoveUp_" + taskRow.taskId
                theme: widget.theme
                visible: widget.ordering
                Layout.preferredWidth: 48
                Layout.alignment: Qt.AlignTop
                baseHeight: 50
                plain: true
                text: "↑"
                label: taskRow.taskLabel + " 위로 이동"
                enabled: widget.canOrder && !widget.pendingMove && !tasks.saving && taskRow.index > 0
                // A keyed row can survive a change in neighbours during a
                // pointer press. Do not reinterpret that press against them.
                property var pressedNeighbor: null
                onPressed: pressedNeighbor = taskRow.neighborId(-1)
                onCanceled: pressedNeighbor = null
                onClicked: {
                    const expected = pressedNeighbor === null ? taskRow.neighborId(-1) : pressedNeighbor;
                    pressedNeighbor = null;
                    taskRow.requestMove(-1, expected);
                }
            }
            TouchButton {
                objectName: "taskMoveDown_" + taskRow.taskId
                theme: widget.theme
                visible: widget.ordering
                Layout.preferredWidth: 48
                Layout.alignment: Qt.AlignTop
                baseHeight: 50
                plain: true
                text: "↓"
                label: taskRow.taskLabel + " 아래로 이동"
                enabled: widget.canOrder && !widget.pendingMove && !tasks.saving && taskRow.index + 1 < rows.count
                // A keyed row can survive a change in neighbours during a
                // pointer press. Do not reinterpret that press against them.
                property var pressedNeighbor: null
                onPressed: pressedNeighbor = taskRow.neighborId(1)
                onCanceled: pressedNeighbor = null
                onClicked: {
                    const expected = pressedNeighbor === null ? taskRow.neighborId(1) : pressedNeighbor;
                    pressedNeighbor = null;
                    taskRow.requestMove(1, expected);
                }
            }
        }
    }
    TouchButton {
        objectName: "tasksMore"
        theme: widget.theme
        Layout.fillWidth: true
        visible: widget.moreCount > 0
        baseHeight: 48
        plain: true
        text: "할 일 " + widget.moreCount + "개 더 보기"
        onClicked: widget.showAllRequested()
    }
    Text {
        objectName: "tasksEmpty"
        visible: text !== ""
        Layout.fillWidth: true
        text: widget.searching && widget.shownItems.length === 0
            ? "일치하는 할 일이 없습니다. 검색어 또는 진행 중/전체 필터를 확인하세요."
            : Logic.emptyMessage(tasks.items.length, tasks.visibleItems.length)
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        Accessible.role: Accessible.StaticText
        Accessible.name: text
        color: widget.theme.secondary
        font.family: widget.theme.fontFamily
        font.pixelSize: widget.theme.typeScale.control
    }
    RowLayout {
        objectName: "taskUndoRow"
        Layout.fillWidth: true
        visible: widget.undoItem !== null
        spacing: 8
        Text {
            Layout.fillWidth: true
            text: widget.undoItem ? "삭제함 · " + widget.undoItem.text : ""
            textFormat: Text.PlainText
            Layout.minimumWidth: 0
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
            maximumLineCount: 2
            elide: Text.ElideRight
            color: widget.theme.secondary
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.caption + 1
        }
        TouchButton {
            id: undoButton
            objectName: "taskUndo"
            theme: widget.theme
            baseHeight: 48
            plain: true
            symbol: "edit-undo"
            text: "되돌리기"
            label: widget.undoItem ? "삭제한 할 일 " + widget.undoItem.text + " 되돌리기" : "삭제한 할 일 되돌리기"
            enabled: widget.canUndo
            property var heldIntent: undefined
            onPressed: heldIntent = widget.undoIntent()
            onCanceled: heldIntent = undefined
            onClicked: {
                const expected = heldIntent === undefined ? widget.undoIntent() : heldIntent;
                heldIntent = undefined;
                widget.undoRemove(expected);
            }
        }
    }
    Text {
        Layout.fillWidth: true
        visible: text !== ""
        objectName: "tasksStatus"
        // Only this list's own results: a theme or preset message from another sheet never shows here.
        text: widget.submitting || widget.pendingClear.length > 0 || widget.pendingUndo !== "" || widget.pendingMove !== null ? "저장 중…" : widget.submissionMessage || tasks.message || ""
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: widget.theme.berry
        font.family: widget.theme.fontFamily
        font.pixelSize: widget.theme.typeScale.caption + 1
        Accessible.role: Accessible.AlertMessage
    }
}
