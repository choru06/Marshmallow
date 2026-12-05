pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: widget
    required property var theme
    readonly property alias state: tasks
    property string pendingAdd: ""
    property string submittedDraft: ""
    // The committed part of the field when it was submitted; the input method
    // may drop or commit the hand-added syllable while the field is read-only.
    property string submittedBase: ""
    property string submissionMessage: ""
    // Recently deleted tasks (newest last, up to five), offered back for a few
    // seconds after the last deletion. undoItem is the one the button restores next.
    property var undoStack: []
    readonly property var undoItem: undoStack.length ? undoStack[undoStack.length - 1].item : null
    // 0 lists every task; a desktop card shows the first few and links to the page.
    property int rowLimit: 0
    readonly property var shownItems: rowLimit > 0 ? tasks.visibleItems.slice(0, rowLimit) : tasks.visibleItems
    readonly property int moreCount: tasks.visibleItems.length - shownItems.length
    signal showAllRequested()
    spacing: 10
    Timer { id: undoWindow; interval: 6000; onTriggered: widget.undoStack = [] }
    TasksState { id: tasks; theme: widget.theme }

    // The draft as shown: committed text plus a syllable still being composed.
    function draftText() {
        if (!entry.inputMethodComposing || entry.preeditText === "") return entry.text;
        const at = Math.max(0, Math.min(entry.cursorPosition, entry.text.length));
        return entry.text.slice(0, at) + entry.preeditText + entry.text.slice(at);
    }
    function submit() {
        if (pendingAdd) return;
        // Tapping "추가" does not move the keyboard focus, so the input method
        // may still hold the last Korean syllable. Commit it first, and if it
        // stays composing, add what is shown rather than drop the syllable.
        if (entry.inputMethodComposing && entry.activeFocus) Qt.inputMethod.commit();
        const draft = draftText().slice(0, tasks.textLimit);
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
        if (!pendingAdd) return;
        if (tasks.savedItems.some(item => item.id === pendingAdd)) {
            // Clear only what was submitted; clear() also cancels a pre-edit.
            if (draftText().slice(0, tasks.textLimit) === submittedDraft || entry.text === submittedBase) entry.clear();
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
    function undoRemove() {
        if (!undoStack.length) return;
        const last = undoStack[undoStack.length - 1];
        undoStack = undoStack.slice(0, -1);
        // Keep offering the older deletions for a fresh few seconds.
        if (undoStack.length) undoWindow.restart();
        else undoWindow.stop();
        if (tasks.restore(last.item, last.index)) Qt.callLater(() => widget.focusTask(last.item.id));
    }
    function focusTask(id) {
        for (let index = 0; index < rows.count; index++) {
            const row = rows.itemAt(index);
            if (row && row.taskId === id) { row.focusAction(); return; }
        }
        entry.forceActiveFocus(Qt.TabFocusReason);
    }
    function changeTask(id, remove) {
        const visible = tasks.visibleItems;
        const at = visible.findIndex(item => item.id === id);
        const next = visible[at + 1] || visible[at - 1];
        const all = tasks.items;
        const removed = remove ? all.find(item => item.id === id) : null;
        const removedIndex = remove ? all.findIndex(item => item.id === id) : -1;
        const accepted = remove ? tasks.remove(id) : tasks.toggle(id);
        if (accepted && removed) {
            undoStack = undoStack.concat([{item: removed, index: removedIndex}]).slice(-5);
            undoWindow.restart();
        }
        if (accepted) Qt.callLater(() => widget.focusTask(!remove && tasks.showCompleted ? id : next ? next.id : ""));
    }
    Connections {
        target: widget.theme
        ignoreUnknownSignals: true
        function onOptionsSaved(snapshot) { widget.resolveSubmission(); }
        function onOptionsSaveFailed() { widget.resolveSubmission(); }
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
            readOnly: widget.pendingAdd !== "" || !tasks.writable
            placeholderText: "새 할 일"
            Accessible.name: "새 할 일, 최대 160자"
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
            onTextEdited: widget.submissionMessage = ""
            background: Rectangle {
                radius: Math.min(14, widget.theme.radius)
                color: widget.theme.card
                border.width: entry.activeFocus ? 2 : 1
                border.color: entry.activeFocus ? widget.theme.berry : widget.theme.stroke
            }
        }
        TouchButton {
            objectName: "taskAdd"
            theme: widget.theme
            baseHeight: 50
            text: "추가"
            strong: true
            enabled: tasks.writable && !widget.pendingAdd && widget.draftText().trim() !== "" && tasks.items.length < tasks.limit
            onClicked: widget.submit()
        }
    }
    Text {
        objectName: "tasksCount"
        Layout.fillWidth: true
        visible: tasks.items.length > 0
        text: "남은 " + tasks.remainingCount + "개" + (tasks.completedCount > 0 ? " · 완료 " + tasks.completedCount + "개" : "")
        textFormat: Text.PlainText
        color: widget.theme.secondary
        font.family: widget.theme.fontFamily
        font.pixelSize: widget.theme.typeScale.caption + 1
        Accessible.role: Accessible.StaticText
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
    Repeater {
        id: rows
        model: widget.shownItems
        RowLayout {
            id: taskRow
            required property var modelData
            readonly property string taskId: modelData.id
            objectName: "taskRow_" + taskId
            Layout.fillWidth: true
            spacing: 6
            function focusAction() { complete.forceActiveFocus(Qt.TabFocusReason); }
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
                Accessible.name: taskRow.modelData.text
                Accessible.checkable: true
                Accessible.checked: taskRow.modelData.done
                Accessible.onToggleAction: complete.click()
                onClicked: widget.changeTask(taskRow.taskId, false)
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
                        color: taskRow.modelData.done ? widget.theme.berry : "transparent"
                        border.width: taskRow.modelData.done ? 0 : 2
                        border.color: widget.theme.secondary
                        Text {
                            anchors.centerIn: parent
                            text: "✓"
                            visible: taskRow.modelData.done
                            color: widget.theme.paper
                            font.family: widget.theme.fontFamily
                            font.pixelSize: 16
                            Accessible.ignored: true
                        }
                    }
                    Text {
                        id: taskText
                        Layout.fillWidth: true
                        text: taskRow.modelData.text
                        textFormat: Text.PlainText
                        color: taskRow.modelData.done ? widget.theme.secondary : widget.theme.ink
                        font.family: widget.theme.fontFamily
                        font.pixelSize: widget.theme.typeScale.control
                        font.strikeout: taskRow.modelData.done
                        wrapMode: Text.Wrap
                    }
                }
            }
            TouchButton {
                objectName: "taskDelete_" + taskRow.taskId
                theme: widget.theme
                Layout.preferredWidth: 48
                Layout.alignment: Qt.AlignTop
                baseHeight: 50
                plain: true
                enabled: tasks.writable
                symbol: "window-close"
                label: taskRow.modelData.text + " 삭제"
                onClicked: widget.changeTask(taskRow.taskId, true)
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
        visible: tasks.visibleItems.length === 0
        Layout.fillWidth: true
        text: tasks.items.length === 0 ? "할 일이 없습니다." : "남은 할 일이 없습니다."
        wrapMode: Text.Wrap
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
            elide: Text.ElideRight
            color: widget.theme.secondary
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.caption + 1
        }
        TouchButton {
            objectName: "taskUndo"
            theme: widget.theme
            baseHeight: 48
            plain: true
            symbol: "edit-undo"
            text: "되돌리기"
            label: "삭제한 할 일 되돌리기"
            enabled: tasks.writable
            onClicked: widget.undoRemove()
        }
    }
    Text {
        Layout.fillWidth: true
        visible: text !== ""
        objectName: "tasksStatus"
        // Only this list's own results: a theme or preset message from another sheet never shows here.
        text: widget.pendingAdd ? "저장 중…" : widget.submissionMessage || tasks.message || ""
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: widget.theme.berry
        font.family: widget.theme.fontFamily
        font.pixelSize: widget.theme.typeScale.caption + 1
        Accessible.role: Accessible.AlertMessage
    }
}
