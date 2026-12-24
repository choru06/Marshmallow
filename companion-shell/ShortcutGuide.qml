pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "ShortcutCatalog.js" as Catalog
import "ShortcutBinds.js" as Binds
import "ShortcutEditLogic.js" as Edit
import "HangulInputLogic.js" as Hangul

// The built-in keyboard controls, grouped by where they work. Every row can
// take keyboard focus so a screen reader can walk the list.
// In the Marshmallow session the global keys are the ones the compositor
// matches right now (ShortcutLiveKeys.qml): a key the user changed is shown
// as it is, an action without a key says so, and a panel key that a global
// key takes first carries a warning.
// There, once those keys were read and standalone/shortcut_settings.py says
// that the user's compositor.toml can be edited, a row whose key belongs to
// the compositor gets a "키 바꾸기" button that opens ShortcutEditSheet.qml.
// Everywhere else the guide is read-only and nothing is asked of the helper.
// In the standalone session the guide also lists the key that switches
// between Korean and English, under "글자 입력": the input method takes that
// key, not the compositor, and the standalone daemon's read-only
// `hangul-input status` says which key it is.
Item {
    id: guide
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property bool mirroredLayout: LayoutMirroring.enabled
    readonly property var catalogGroups: Catalog.visibleGroups({
        standalone: stateModel.standaloneMode !== false,
        profileShortcuts: stateModel.profileShortcuts === true,
        profileKeymap: stateModel.profileKeymap,
        profileBackend: stateModel.profileBackend,
        taskManagerShortcut: stateModel.taskManagerShortcut === true,
        magnifierAvailable: stateModel.magnifierAvailable === true
    })
    // What the compositor answered, or null: then the built-in list stands.
    readonly property var liveKeys: liveSource.live
    readonly property var keyGroups: liveKeys
        ? Binds.merge(Catalog.groups, catalogGroups, liveKeys, Catalog.spokenChord) : catalogGroups
    // Set only in the standalone session, whose daemon answers about Korean input.
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    readonly property bool inputSupported: daemon.length > 0 && stateModel.standaloneMode !== false
    // HangulInputLogic.status() of the daemon's last report, or null. While
    // the guide asks again the previous answer stays, so the list does not jump.
    property var inputSeen: null
    readonly property var groups: Binds.withInput(keyGroups, inputSupported ? inputSeen : null)
    // Listed actions that have no key, or whose key a global key takes first.
    readonly property int issueCount: liveKeys ? Binds.issueCount(groups) : 0
    readonly property string liveStatus: liveKeys
        ? (issueCount > 0 ? "지금 실제로 동작하는 키예요. 키가 없거나 겹치는 동작이 " + issueCount + "개 있어요."
                          : "지금 실제로 동작하는 키예요.")
        : liveSource.phase === "unavailable" ? "지금 쓰는 키를 읽지 못해서 기본 단축키를 보여 줘요." : ""
    readonly property var shownGroups: Catalog.filterGroups(groups, search.text)
    readonly property int resultCount: shownGroups.reduce((count, group) => count + group.entries.length, 0)
    implicitHeight: Math.min(560, searchBar.implicitHeight + 8 + column.implicitHeight)

    // --- Changing a key -------------------------------------------------
    property string editScript: Quickshell.shellPath("standalone/shortcut_settings.py")
    // Edit.state() of the helper's last reading, then of every change it
    // reported; null until it has answered.
    property var editState: null
    readonly property bool editing: liveSource.supported && liveKeys !== null && Edit.editable(editState)
    // Why no key can be changed here, when the helper named a reason.
    readonly property string editBlocked: liveSource.supported && liveKeys !== null ? Edit.reasonText(editState) : ""
    // What the last change did, or why it did not happen.
    property string editMessage: ""
    // The row whose key is being changed, {groupId, entryId}, or null.
    property var editTarget: null
    readonly property var editEntry: editTarget !== null ? findEntry(editTarget.groupId, editTarget.entryId) : null
    readonly property var noOffer: ({chords: [], reset: [], editable: false})
    readonly property var editOffer: editing && editEntry !== null
        ? Edit.rowState(editTarget.groupId, editEntry, Catalog.groups, liveKeys, editState) : noOffer
    readonly property bool editorOpen: editorLoader.active
    // The change the helper is making now, {kind, label, target, lost}, or null.
    property var editJob: null
    readonly property bool editBusy: editJob !== null
    // "모두 기본값으로" was pressed and waits for its answer.
    property bool confirmResetAll: false
    property bool editReady: false
    // A reading that was started before a change says nothing about the file now.
    property bool staleRead: false
    // The helper's reply to a change already said what the file holds.
    property bool skipRead: false
    // Where the keyboard returns after a change: {groupId, entryId}; an empty
    // groupId stands for "모두 기본값으로".
    property var focusTarget: null
    // The list is rebuilt once the changed keys were read; focus is put back then too.
    property bool refocusAfterRefresh: false

    // A shortcut is an instruction, not decoration: no modifier or key
    // name may be replaced by an ellipsis. Keep the + with its next key.
    function capGeometry(available, natural, plusWidth, gap) {
        const safe = n => Number.isFinite(n) ? Math.max(0, n) : 0;
        const limit = safe(available), face = safe(natural), sign = safe(plusWidth);
        const spacing = sign > 0 ? safe(gap) : 0;
        const stacked = sign > 0 && limit < sign + spacing + Math.min(face, 24);
        const width = Math.min(limit, face + sign + spacing);
        const prefix = Math.min(width, sign);
        return {width: width, stacked: stacked, plusWidth: prefix,
            faceWidth: stacked ? width : Math.max(0, width - prefix - spacing),
            faceX: stacked ? 0 : prefix + spacing};
    }
    function clearSearch() {
        if (search.inputMethodComposing) Qt.inputMethod.reset();
        search.forceActiveFocus(Qt.TabFocusReason);
        search.clear();
    }
    function findEntry(groupId, entryId) {
        for (let g = 0; g < groups.length; g++) {
            if (groups[g].id !== groupId) continue;
            for (let e = 0; e < groups[g].entries.length; e++)
                if (groups[g].entries[e].id === entryId) return groups[g].entries[e];
        }
        return null;
    }
    function readEditState() {
        if (!editReady || !visible || !liveSource.supported || liveKeys === null) return false;
        // The reading under way is still new enough unless a change overtakes it.
        if (reader.running) return true;
        const command = Edit.command(editScript, "get", null, "");
        return command !== null && reader.start(command);
    }
    function openEditor(groupId, entryId) {
        if (!editing || editBusy || editorOpen) return false;
        const entry = findEntry(groupId, entryId);
        if (entry === null || !Edit.rowState(groupId, entry, Catalog.groups, liveKeys, editState).editable) return false;
        editMessage = "";
        confirmResetAll = false;
        editTarget = {groupId: groupId, entryId: entryId};
        return true;
    }
    function closeEditor(refocus) {
        if (editTarget === null) return;
        const target = editTarget;
        editTarget = null;
        if (refocus) {
            focusTarget = target;
            Qt.callLater(guide.restoreFocus);
        }
    }
    function focusEditor() {
        if (editorLoader.item) editorLoader.item.focusFirst();
    }
    function refocusEditor() {
        if (editorLoader.item) editorLoader.item.reclaimFocus();
    }
    function startChange(kind, request, note) {
        if (!editing || editJob !== null || writer.running) return false;
        const command = Edit.command(editScript, kind, request, editState.revision);
        if (command === null || !writer.start(command)) {
            editMessage = Edit.failureText("");
            return false;
        }
        if (reader.running) staleRead = true;
        editMessage = "";
        confirmResetAll = false;
        focusTarget = note.row;
        editJob = note;
        return true;
    }
    function applyMove(request, lost) {
        if (editEntry === null) return false;
        return startChange("move", request, {kind: "move", label: editEntry.label, target: request.to, lost: lost,
                                             row: editTarget});
    }
    function resetRow() {
        if (editEntry === null || editOffer.reset.length === 0) return false;
        return startChange("reset", {keys: editOffer.reset}, {kind: "reset", label: editEntry.label, target: "",
                                                              lost: "", row: editTarget});
    }
    function resetAll() {
        return startChange("reset-all", null, {kind: "reset-all", label: "", target: "", lost: "",
                                               row: {groupId: "", entryId: ""}});
    }
    function changeEnded(result) {
        const job = editJob;
        if (job === null) return;
        const outcome = Edit.result(result);
        if (outcome !== null && outcome.ok) {
            editState = Edit.merged(editState, outcome);
            // The form goes away as it is; the list says what happened.
            editTarget = null;
            editJob = null;
            editMessage = Edit.successText(job.kind, job.label, job.target, outcome.changed,
                                           outcome.displaced !== null ? job.lost : "");
            if (outcome.changed) {
                skipRead = true;
                refocusAfterRefresh = true;
                liveSource.refresh();
            }
            Qt.callLater(guide.restoreFocus);
            return;
        }
        editJob = null;
        editMessage = Edit.failureText(outcome !== null ? outcome.error : "");
        // What is shown may be out of date: the keys are read again, then the file.
        skipRead = false;
        liveSource.refresh();
        // The form keeps the keyboard; without it the list takes it back.
        Qt.callLater(editorOpen ? guide.refocusEditor : guide.restoreFocus);
    }
    function askResetAll() {
        if (!editing || editBusy) return;
        editMessage = "";
        confirmResetAll = true;
        // Enter or Space on the focused button must be the safe answer.
        Qt.callLater(() => {
            if (guide.confirmResetAll) resetAllCancel.forceActiveFocus(Qt.OtherFocusReason);
        });
    }
    function cancelResetAll() {
        if (!confirmResetAll) return;
        confirmResetAll = false;
        focusTarget = {groupId: "", entryId: ""};
        Qt.callLater(guide.restoreFocus);
    }
    function editButton(groupId, entryId) {
        for (let i = 0; i < sections.count; i++) {
            const section = sections.itemAt(i);
            if (section && section.modelData.id === groupId) return section.editButton(entryId);
        }
        return null;
    }
    function focusInside() {
        for (let node = guide.Window.activeFocusItem; node; node = node.parent)
            if (node === guide) return true;
        return false;
    }
    function restoreFocus() {
        const target = focusTarget;
        if (!refocusAfterRefresh) focusTarget = null;
        if (target === null || editorOpen || !visible) return;
        const button = target.groupId === "" ? resetAllButton : editButton(target.groupId, target.entryId);
        if (button && button.visible && button.enabled) button.forceActiveFocus(Qt.OtherFocusReason);
        else search.forceActiveFocus(Qt.OtherFocusReason);
    }
    // The rows were made anew from the keys that were just read.
    function settleFocus() {
        if (!refocusAfterRefresh) return;
        refocusAfterRefresh = false;
        if (focusInside()) focusTarget = null;
        else restoreFocus();
    }
    onLiveKeysChanged: {
        if (liveKeys === null) {
            skipRead = false;
            refocusAfterRefresh = false;
            focusTarget = null;
            return;
        }
        if (refocusAfterRefresh) Qt.callLater(guide.settleFocus);
        if (skipRead) skipRead = false;
        else readEditState();
    }
    // The row that was being edited is gone, or nothing can be edited any more.
    onEditOfferChanged: if (editTarget !== null && !editBusy && !editOffer.editable) closeEditor(true)
    // Asks which key switches to Korean. Read only, and only while the guide
    // is on screen; a request that is still out is not asked twice.
    function askInput() {
        if (!visible || !inputSupported || inputReader.running) return;
        const command = Hangul.command(daemon, "status", null);
        if (command) inputReader.start(command);
    }
    onInputSupportedChanged: {
        if (inputSupported) askInput();
        else inputSeen = null;
    }
    onVisibleChanged: {
        if (visible) {
            askInput();
            return;
        }
        editTarget = null;
        editMessage = "";
        confirmResetAll = false;
        focusTarget = null;
        refocusAfterRefresh = false;
    }
    Component.onCompleted: {
        editReady = true;
        askInput();
    }

    function handleEscape(event) {
        // Esc leaves the editor's key field, then the editor, before anything else.
        if (editorOpen) {
            event.accepted = true;
            if (editorLoader.item) editorLoader.item.back();
            return;
        }
        if (confirmResetAll) {
            event.accepted = true;
            cancelResetAll();
            return;
        }
        if (search.inputMethodComposing) { event.accepted = false; return; }
        if (!search.text.length) { event.accepted = false; return; }
        event.accepted = true;
        clearSearch();
    }
    // Navigate the live Repeater delegates instead of caching row objects or
    // indexes across search/profile changes. Tab keeps its ordinary focus chain.
    function focusBoundary(last) {
        const step = last ? -1 : 1;
        for (let i = last ? sections.count - 1 : 0;
                i >= 0 && i < sections.count; i += step) {
            const section = sections.itemAt(i);
            if (section && section.focusRow(last ? section.rowCount - 1 : 0))
                return true;
        }
        return false;
    }
    function moveRow(sectionIndex, rowIndex, step) {
        const current = sections.itemAt(sectionIndex);
        if (!current) return false;
        if (current.focusRow(rowIndex + step)) return true;
        for (let i = sectionIndex + step; i >= 0 && i < sections.count; i += step) {
            const section = sections.itemAt(i);
            if (section && section.focusRow(step < 0 ? section.rowCount - 1 : 0))
                return true;
        }
        if (step < 0) {
            search.forceActiveFocus(Qt.BacktabFocusReason);
            scroller.scrollToTop();
            return true;
        }
        // No wrapping or scrolling away from the final row.
        return false;
    }
    Keys.onEscapePressed: event => guide.handleEscape(event)
    Keys.onBackPressed: event => {
        if (guide.editorOpen || guide.confirmResetAll) guide.handleEscape(event);
        else event.accepted = false;
    }

    ShortcutLiveKeys {
        id: liveSource
        objectName: "shortcutLiveKeys"
        backend: guide.stateModel.standaloneMode !== false ? String(guide.stateModel.profileBackend || "") : ""
        wanted: guide.visible
    }
    // What the input method says about typing Korean; changes nothing. No
    // answer, or one that is not a report, leaves the row out.
    BridgeProcess {
        id: inputReader
        objectName: "shortcutInputReader"
        // The helper bounds itself at 13 s; this only covers one that hangs.
        timeoutMs: 20000
        onFinished: result => {
            const ok = result !== null && typeof result === "object" && result.ok === true;
            const seen = ok ? Hangul.status(result.value) : null;
            // The same answer again must not rebuild the list under the reader.
            if (JSON.stringify(seen) !== JSON.stringify(guide.inputSeen)) guide.inputSeen = seen;
        }
    }
    // Reads what the editor's block of compositor.toml holds; changes nothing.
    BridgeProcess {
        id: reader
        objectName: "shortcutEditReader"
        timeoutMs: 15000
        onFinished: result => {
            if (guide.staleRead) {
                guide.staleRead = false;
                Qt.callLater(guide.readEditState);
                return;
            }
            if (!guide.visible) return;
            guide.editState = Edit.state(result);
        }
    }
    // Moves or resets a key. The helper bounds every step itself and puts the
    // file back when the compositor does not take the change.
    BridgeProcess {
        id: writer
        objectName: "shortcutEditWriter"
        timeoutMs: 45000
        onFinished: result => guide.changeEnded(result)
    }

    Loader {
        id: editorLoader
        objectName: "shortcutEditorLoader"
        anchors.fill: parent
        active: guide.editTarget !== null && guide.editEntry !== null
        visible: active
        sourceComponent: ShortcutEditSheet {
            objectName: "shortcutEditSheet"
            theme: guide.theme
            label: guide.editEntry !== null ? guide.editEntry.label : ""
            chords: guide.editOffer.chords
            resetKeys: guide.editOffer.reset
            all: Catalog.groups
            live: guide.liveKeys
            busy: guide.editBusy
            message: guide.editMessage
            onApplyRequested: (request, lost) => guide.applyMove(request, lost)
            onResetRequested: guide.resetRow()
            onCancelRequested: guide.closeEditor(true)
        }
        onLoaded: Qt.callLater(guide.focusEditor)
    }

    RowLayout {
        id: searchBar
        visible: !guide.editorOpen
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        spacing: 8
        ToolField {
            id: search
            objectName: "shortcutSearch"
            theme: guide.theme
            label: "단축키 검색"
            placeholderText: "동작 또는 키 검색"
            maximumLength: 120
            Layout.minimumWidth: 48
            onTextChanged: if (scroller) scroller.scrollToTop()
            Keys.onEscapePressed: event => guide.handleEscape(event)
            Keys.onDownPressed: event => {
                if (inputMethodComposing || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                    event.accepted = false;
                    return;
                }
                event.accepted = guide.focusBoundary(false);
            }
        }
        TouchButton {
            objectName: "shortcutClearSearch"
            theme: guide.theme
            symbol: "dismiss"
            label: "검색어 지우기"
            Layout.preferredWidth: 48
            enabled: search.text.length > 0
            onClicked: guide.clearSearch()
        }
    }

    FocusScrollView {
        id: scroller
        objectName: "shortcutGuideScroll"
        visible: !guide.editorOpen
        anchors.top: searchBar.bottom
        anchors.topMargin: 8
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        ColumnLayout {
            id: column
            width: scroller.availableWidth
            spacing: 8
            ToolLabel {
                objectName: "shortcutSearchResult"
                theme: guide.theme
                visible: search.text.trim().length > 0
                Layout.fillWidth: true
                text: guide.resultCount ? "단축키 " + guide.resultCount + "개"
                    : "검색 결과가 없어요. 다른 동작이나 키로 찾아 보세요."
            }
            ToolLabel {
                objectName: "shortcutLiveStatus"
                theme: guide.theme
                visible: text.length > 0 && search.text.trim().length === 0
                Layout.fillWidth: true
                text: guide.liveStatus
            }
            ToolLabel {
                objectName: "shortcutEditStatus"
                theme: guide.theme
                visible: text.length > 0
                Layout.fillWidth: true
                text: guide.editorOpen ? "" : guide.editMessage
                Accessible.role: Accessible.AlertMessage
            }
            ToolLabel {
                objectName: "shortcutEditBlocked"
                theme: guide.theme
                visible: text.length > 0 && search.text.trim().length === 0
                Layout.fillWidth: true
                text: guide.editBlocked
            }
            ToolLabel {
                objectName: "shortcutEditAbout"
                theme: guide.theme
                visible: guide.editing && search.text.trim().length === 0
                Layout.fillWidth: true
                text: "연필 단추가 있는 줄은 키를 바꿀 수 있어요. 단추가 없는 줄은 그 화면 안에서만 쓰는 키이거나 여기서 바꿀 수 없는 키예요."
            }
            Repeater {
                id: sections
                model: guide.shownGroups
                ColumnLayout {
                    id: section
                    required property var modelData
                    required property int index
                    readonly property int rowCount: shortcutRows.count
                    Layout.fillWidth: true
                    Layout.bottomMargin: 8
                    spacing: 8
                    function focusRow(index) {
                        if (index < 0 || index >= shortcutRows.count) return false;
                        const item = shortcutRows.itemAt(index);
                        if (!item || !item.visible || !item.enabled) return false;
                        item.forceActiveFocus(Qt.OtherFocusReason);
                        return true;
                    }
                    // The "키 바꾸기" button of a row, or null.
                    function editButton(entryId) {
                        for (let i = 0; i < shortcutRows.count; i++) {
                            const item = shortcutRows.itemAt(i);
                            if (item && item.modelData.id === entryId) return item.editControl;
                        }
                        return null;
                    }
                    Text {
                        objectName: "shortcutGroupTitle_" + section.modelData.id
                        Layout.fillWidth: true
                        Layout.leftMargin: 4
                        text: section.modelData.title
                        color: guide.theme.ink
                        wrapMode: Text.Wrap
                        font.family: guide.theme.fontFamily
                        font.variableAxes: guide.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: guide.theme.typeScale.control
                        Accessible.role: Accessible.Heading
                        Accessible.name: text
                    }
                    Group {
                        objectName: "shortcutGroup_" + section.modelData.id
                        theme: guide.theme
                        Repeater {
                            id: shortcutRows
                            model: section.modelData.entries
                            Item {
                                id: row
                                required property var modelData
                                required property int index
                                // What the editor can do with this row; nothing outside the Marshmallow session.
                                readonly property var offer: guide.editing
                                    ? Edit.rowState(section.modelData.id, modelData, Catalog.groups, guide.liveKeys, guide.editState)
                                    : guide.noOffer
                                // Room for the "키 바꾸기" button at the row's end, only when there is one.
                                readonly property real editSpace: offer.editable ? 52 : 0
                                readonly property real lead: guide.mirroredLayout ? editSpace : 0
                                readonly property Item editControl: editLoader.item
                                readonly property real inner: Math.max(0, width - 32 - editSpace)
                                // Natural width of the key caps on one line.
                                readonly property real keysNatural: {
                                    let total = 0;
                                    for (let i = 0; i < chords.count; i++) {
                                        const chord = chords.itemAt(i);
                                        if (chord) total += chord.naturalWidth + (i > 0 ? keys.spacing : 0);
                                    }
                                    return total;
                                }
                                // Narrow screens and large text put the keys under the action.
                                readonly property bool stacked: label.implicitWidth + 16 + keysNatural > inner
                                // A row with a note is taller by the note; the action and
                                // its keys keep their place in the part above it.
                                readonly property real noteSpace: note.visible ? note.height + 6 : 0
                                objectName: "shortcut_" + section.modelData.id + "_" + modelData.id
                                Layout.fillWidth: true
                                implicitHeight: Math.max(48, (stacked ? label.height + 8 + keys.height
                                                                      : Math.max(label.height, keys.height)) + 20) + noteSpace
                                activeFocusOnTab: true
                                Accessible.role: Accessible.StaticText
                                Accessible.name: Catalog.accessibleName(modelData)
                                Accessible.focusable: true
                                Keys.onPressed: event => {
                                    // Do not consume modified keys, Tab, or Escape.
                                    // Escape still bubbles to the guide's search handler.
                                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                                        event.accepted = false;
                                        return;
                                    }
                                    switch (event.key) {
                                    case Qt.Key_Up:
                                        guide.moveRow(section.index, row.index, -1);
                                        break;
                                    case Qt.Key_Down:
                                        guide.moveRow(section.index, row.index, 1);
                                        break;
                                    case Qt.Key_Home:
                                        guide.focusBoundary(false);
                                        break;
                                    case Qt.Key_End:
                                        guide.focusBoundary(true);
                                        break;
                                    default:
                                        event.accepted = false;
                                        return;
                                    }
                                    event.accepted = true;
                                }

                                Rectangle {
                                    objectName: "shortcutFocusRing"
                                    anchors.fill: parent
                                    anchors.margins: 3
                                    radius: Math.max(0, Math.min(guide.theme.radius, height / 2) - 3)
                                    color: "transparent"
                                    border.width: 2
                                    border.color: guide.theme.berry
                                    visible: row.activeFocus
                                }
                                Rectangle {
                                    visible: row.index < section.modelData.entries.length - 1
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    anchors.leftMargin: 16
                                    anchors.rightMargin: 16
                                    height: 1
                                    color: guide.theme.tint
                                }
                                // Only a row whose key the compositor owns and the helper can move has it.
                                Loader {
                                    id: editLoader
                                    active: row.offer.editable
                                    visible: active
                                    x: guide.mirroredLayout ? 4 : row.width - 4 - width
                                    y: Math.max(0, (row.height - row.noteSpace - height) / 2)
                                    width: 48
                                    height: 48
                                    sourceComponent: TouchButton {
                                        objectName: "shortcutEdit_" + section.modelData.id + "_" + row.modelData.id
                                        theme: guide.theme
                                        plain: true
                                        symbol: "document-edit"
                                        label: row.modelData.label + " 키 바꾸기"
                                        onClicked: guide.openEditor(section.modelData.id, row.modelData.id)
                                    }
                                }
                                Text {
                                    id: label
                                    x: row.lead + (!row.stacked && guide.mirroredLayout ? 16 + keys.width + 16 : 16)
                                    y: row.stacked ? 10 : (row.height - row.noteSpace - height) / 2
                                    width: row.stacked ? row.inner : Math.max(0, row.inner - keys.width - 16)
                                    text: row.modelData.label
                                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                                    color: guide.theme.ink
                                    font.family: guide.theme.fontFamily
                                    font.variableAxes: guide.theme.fontAxes(Font.Normal)
                                    font.pixelSize: guide.theme.typeScale.control
                                    Accessible.ignored: true
                                }
                                // Why the row has no key, or which global key takes its key.
                                Text {
                                    id: note
                                    objectName: "shortcutNote"
                                    visible: text.length > 0
                                    x: row.lead + 16
                                    y: row.height - 10 - height
                                    width: row.inner
                                    text: typeof row.modelData.note === "string" ? row.modelData.note : ""
                                    textFormat: Text.PlainText
                                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                                    color: guide.theme.secondary
                                    font.family: guide.theme.fontFamily
                                    font.variableAxes: guide.theme.fontAxes(Font.Normal)
                                    font.pixelSize: guide.theme.typeScale.caption
                                    Accessible.ignored: true
                                }
                                Flow {
                                    id: keys
                                    objectName: "shortcutKeys"
                                    x: row.lead + (row.stacked || guide.mirroredLayout ? 16 : 16 + row.inner - width)
                                    y: row.stacked ? label.y + label.height + 8 : (row.height - row.noteSpace - height) / 2
                                    width: Math.min(row.inner, row.keysNatural)
                                    spacing: 6
                                    layoutDirection: guide.mirroredLayout ? Qt.RightToLeft : Qt.LeftToRight
                                    Accessible.ignored: true
                                    Repeater {
                                        id: chords
                                        model: row.modelData.keys
                                        Flow {
                                            id: chord
                                            objectName: "shortcutChord"
                                            width: Math.min(row.inner, naturalWidth)
                                            readonly property real naturalWidth: {
                                                let total = alternative.visible ? alternative.implicitWidth + spacing : 0;
                                                for (let i = 0; i < caps.count; i++) {
                                                    const item = caps.itemAt(i);
                                                    if (item) total += item.naturalWidth + (i > 0 ? spacing : 0);
                                                }
                                                return total;
                                            }
                                            required property var modelData
                                            required property int index
                                            spacing: 4
                                            Text {
                                                id: alternative
                                                visible: chord.index > 0
                                                text: "또는"
                                                width: Math.min(implicitWidth, chord.width)
                                                wrapMode: Text.WrapAnywhere
                                                color: guide.theme.secondary
                                                font.family: guide.theme.fontFamily
                                                font.variableAxes: guide.theme.fontAxes(Font.Normal)
                                                font.pixelSize: guide.theme.typeScale.caption
                                            }
                                            Repeater {
                                                id: caps
                                                model: chord.modelData
                                                Item {
                                                    id: cap
                                                    required property string modelData
                                                    required property int index
                                                    readonly property real spacing: 4
                                                    TextMetrics { id: keyMetrics; text: cap.modelData; font: capText.font }
                                                    FontMetrics { id: keyFont; font: capText.font }
                                                    readonly property real faceNatural: Math.max(keyFont.height + 10, Math.ceil(keyMetrics.advanceWidth) + 16)
                                                    readonly property real signNatural: cap.index > 0 ? plus.implicitWidth : 0
                                                    readonly property real naturalWidth: faceNatural + (cap.index > 0 ? signNatural + spacing : 0)
                                                    readonly property var pose: guide.capGeometry(chord.width, faceNatural, signNatural, spacing)
                                                    width: pose.width
                                                    implicitHeight: pose.stacked ? plus.height + spacing + keyFace.height
                                                        : Math.max(keyFace.height, plus.visible ? plus.height : 0)
                                                    Text {
                                                        id: plus
                                                        visible: cap.index > 0
                                                        width: cap.pose.plusWidth
                                                        x: cap.pose.stacked ? (cap.width - width) / 2 : 0
                                                        y: cap.pose.stacked ? 0 : (cap.height - height) / 2
                                                        wrapMode: Text.WrapAnywhere
                                                        horizontalAlignment: Text.AlignHCenter
                                                        text: "+"
                                                        color: guide.theme.secondary
                                                        font.family: guide.theme.fontFamily
                                                        font.pixelSize: guide.theme.typeScale.caption
                                                    }
                                                    // A key cap: the stroke shows below the face like a key's edge.
                                                    Rectangle {
                                                        id: keyFace
                                                        objectName: "shortcutKeyCap"
                                                        x: cap.pose.faceX
                                                        y: cap.pose.stacked ? plus.height + cap.spacing : (cap.height - height) / 2
                                                        width: cap.pose.faceWidth
                                                        height: capText.contentHeight + 10
                                                        radius: Math.min(8, width / 2, height / 2)
                                                        color: guide.theme.stroke
                                                        Rectangle {
                                                            anchors.fill: parent
                                                            anchors.bottomMargin: 2
                                                            radius: parent.radius
                                                            color: guide.theme.tint
                                                            gradient: guide.theme.highContrast === true || guide.theme.reduceTransparency === true || (guide.theme.effectiveGraphicsQuality || guide.theme.graphicsQuality) === "simple" ? null : sugarFinish
                                                            Gradient {
                                                                id: sugarFinish
                                                                GradientStop { position: 0; color: Qt.tint(guide.theme.tint, Qt.rgba(1,1,1,0.10)) }
                                                                GradientStop { position: 1; color: guide.theme.tint }
                                                            }
                                                        }
                                                        Text {
                                                            id: capText
                                                            anchors.centerIn: parent
                                                            anchors.verticalCenterOffset: -1
                                                            objectName: "shortcutKeyText"
                                                            text: cap.modelData
                                                            width: Math.max(0, keyFace.width - Math.min(8, keyFace.width / 4))
                                                            horizontalAlignment: Text.AlignHCenter
                                                            wrapMode: Text.WrapAnywhere
                                                            color: guide.theme.ink
                                                            font.family: guide.theme.fontFamily
                                                            font.variableAxes: guide.theme.fontAxes(Font.Bold)
                                                            font.weight: Font.Bold
                                                            font.pixelSize: guide.theme.typeScale.caption
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            // Everything the editor wrote goes away; the user's own lines stay.
            ColumnLayout {
                objectName: "shortcutResetAllArea"
                visible: guide.editing && guide.editState.managed.length > 0 && search.text.trim().length === 0
                Layout.fillWidth: true
                Layout.bottomMargin: 8
                spacing: 8
                TouchButton {
                    id: resetAllButton
                    objectName: "shortcutResetAll"
                    theme: guide.theme
                    visible: !guide.confirmResetAll
                    symbol: "edit-undo"
                    text: "모두 기본값으로"
                    label: "여기서 바꾼 단축키를 모두 기본값으로 되돌리기"
                    enabled: !guide.editBusy
                    onClicked: guide.askResetAll()
                }
                ToolLabel {
                    objectName: "shortcutResetAllQuestion"
                    theme: guide.theme
                    visible: guide.confirmResetAll
                    text: "여기서 바꾼 키를 모두 되돌릴까요? 설정 파일에 직접 쓴 단축키는 그대로 있어요."
                    Accessible.role: Accessible.AlertMessage
                }
                Flow {
                    visible: guide.confirmResetAll
                    Layout.fillWidth: true
                    spacing: 8
                    TouchButton {
                        id: resetAllCancel
                        objectName: "shortcutResetAllCancel"
                        theme: guide.theme
                        text: "그대로 두기"
                        label: "바꾼 단축키 그대로 두기"
                        onClicked: guide.cancelResetAll()
                    }
                    TouchButton {
                        objectName: "shortcutResetAllConfirm"
                        theme: guide.theme
                        text: "모두 되돌리기"
                        label: "바꾼 단축키 모두 되돌리기"
                        enabled: !guide.editBusy
                        onClicked: guide.resetAll()
                    }
                }
            }
        }
    }
}
