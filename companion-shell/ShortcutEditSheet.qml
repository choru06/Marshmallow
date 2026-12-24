// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ShortcutEditLogic.js" as Edit

// The form that gives one action of the shortcut guide another key. It only
// asks: ShortcutGuide.qml runs the helper and says here how a change ended.
//
// A combination the compositor already uses never reaches the shell, so a
// combination is not pressed as a whole. The keys to hold are chosen with the
// four switches, and the key field takes one plain key press. Esc leaves the
// key field first and the form second, and is never taken as a key.
Item {
    id: sheet
    required property var theme
    // The action, in the guide's words.
    property string label: ""
    // Edit.movable(): the keys of this action that can be moved.
    property var chords: []
    // Edit.resetKeys(): not empty when the editor has changed this action.
    property var resetKeys: []
    // ShortcutCatalog.groups and the live keys, to name what a key already does.
    property var all: []
    property var live: null
    // A change is running.
    property bool busy: false
    // Why the last change did not happen.
    property string message: ""

    // request: {from, to, takeOver}; lost: the action that gives up the key, or "".
    signal applyRequested(var request, string lost)
    signal resetRequested()
    signal cancelRequested()

    // Which of the action's keys is being moved.
    property string sourceId: ""
    readonly property var source: {
        for (let i = 0; i < chords.length; i++)
            if (chords[i].id === sourceId) return chords[i];
        return chords.length > 0 ? chords[0] : null;
    }
    // The switches that are on, {Super: true, ...}, and the pressed key.
    property var held: ({})
    property string key: ""
    // The key field waits for a key press.
    property bool listening: false
    // The press that ends the wait has come; the field closes when that key is
    // let go, so that a key held a little too long does nothing anywhere else.
    property bool leaving: false
    property string pressNote: ""
    // "Take this key from the other action" was switched on for this combination.
    property bool takeOver: false
    readonly property string target: Edit.combination(held, key)
    readonly property string heldText: Edit.modifierNames.filter(name => sheet.held[name] === true).join(" + ")
    readonly property var taken: target !== "" ? Edit.conflict(all, live, source, target) : null
    readonly property string takenLabel: taken !== null ? taken.label : ""
    readonly property string problem: key !== "" ? Edit.problem(source, target) : ""
    readonly property bool ready: !busy && source !== null && target !== "" && problem === ""
        && (taken === null || takeOver)
    // A yes for one combination, or for one action that loses its key, is not a yes for another.
    onTargetChanged: takeOver = false
    onTakenLabelChanged: takeOver = false
    onBusyChanged: if (busy) settle(false)

    function choose(chord) {
        sourceId = chord ? chord.id : "";
        const split = chord ? Edit.parts(chord.keys) : null;
        const next = {};
        // Start from the keys it is held with now: often only the last key changes.
        if (split) for (let i = 0; i < split.held.length; i++) next[split.held[i]] = true;
        held = next;
        key = "";
        pressNote = "";
    }
    function toggle(name) {
        if (busy) return;
        const next = {};
        for (let i = 0; i < Edit.modifierNames.length; i++) {
            const modifier = Edit.modifierNames[i];
            if ((held[modifier] === true) !== (modifier === name)) next[modifier] = true;
        }
        held = next;
    }
    function listen() {
        if (busy || source === null) return;
        pressNote = "";
        listening = true;
        catcher.forceActiveFocus(Qt.OtherFocusReason);
    }
    function settle(back) {
        if (!listening) return;
        listening = false;
        leaving = false;
        if (back) keyButton.forceActiveFocus(Qt.OtherFocusReason);
    }
    // One key press in the key field. Everything pressed there stays there.
    function take(event) {
        event.accepted = true;
        if (event.isAutoRepeat || leaving) return;
        const name = Edit.keyName(event.key, (event.modifiers & Qt.KeypadModifier) !== 0);
        // A key to hold is chosen with its switch, not here.
        if (name === "modifier") return;
        if (name === "") {
            pressNote = Edit.pressText(name);
            return;
        }
        // Esc only leaves the field; any other key is the new key.
        if (name !== "escape") key = name;
        pressNote = "";
        leaving = true;
    }
    function release(event) {
        event.accepted = true;
        if (leaving && !event.isAutoRepeat) settle(true);
    }
    function apply() {
        if (!ready) return false;
        applyRequested({from: source.keys, to: target, takeOver: taken !== null}, takenLabel);
        return true;
    }
    // Esc: out of the key field first, then out of the form. A running change is waited for.
    function back() {
        if (listening) settle(true);
        else if (!busy) cancelRequested();
    }
    function focusFirst() {
        const item = source !== null ? keyButton : resetButton.visible ? resetButton : cancelButton;
        item.forceActiveFocus(Qt.TabFocusReason);
    }
    // A change that did not happen leaves the form open, but its buttons were
    // unavailable meanwhile and the keyboard is on none of them. Asked for by
    // the guide, which is still there when this form is not.
    function reclaimFocus() {
        if (busy || !visible) return;
        for (let node = sheet.Window.activeFocusItem; node; node = node.parent)
            if (node === sheet) return;
        const item = applyButton.visible && applyButton.enabled ? applyButton
            : source !== null ? keyButton : cancelButton;
        item.forceActiveFocus(Qt.OtherFocusReason);
    }
    Component.onCompleted: choose(chords.length > 0 ? chords[0] : null)

    // The key field. It has the keyboard only while it waits for one key, and
    // is drawn by the button that starts it.
    Item {
        id: catcher
        objectName: "shortcutEditCatcher"
        Accessible.role: Accessible.StaticText
        Accessible.name: "키를 하나 눌러 주세요. Esc 키를 누르면 그만둬요."
        Accessible.focusable: sheet.listening
        Keys.onPressed: event => {
            if (sheet.listening) sheet.take(event);
        }
        Keys.onReleased: event => {
            if (sheet.listening) sheet.release(event);
        }
        onActiveFocusChanged: if (!activeFocus) sheet.settle(false)
    }
    FocusScrollView {
        id: scroller
        objectName: "shortcutEditScroll"
        anchors.fill: parent
        ColumnLayout {
            width: scroller.availableWidth
            spacing: 8
            ToolLabel {
                objectName: "shortcutEditTitle"
                theme: sheet.theme
                heading: true
                text: "‘" + sheet.label + "’ 키 바꾸기"
            }
            ToolLabel {
                objectName: "shortcutEditCurrent"
                theme: sheet.theme
                text: sheet.source === null ? "지금은 이 동작에 바꿀 수 있는 키가 없어요."
                    : sheet.chords.length > 1 ? "이 동작에는 키가 여러 개 있어요. 바꿀 키를 골라 주세요."
                    : "지금 키는 " + Edit.chordText(sheet.source.keys) + "예요."
            }
            Flow {
                objectName: "shortcutEditSources"
                visible: sheet.chords.length > 1
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: sheet.chords.length > 1 ? sheet.chords : []
                    TouchButton {
                        id: sourceButton
                        required property var modelData
                        required property int index
                        objectName: "shortcutEditSource_" + index
                        theme: sheet.theme
                        text: Edit.chordText(modelData.keys)
                        label: text + " 키 바꾸기"
                        accent: sheet.source !== null && sheet.source.id === modelData.id
                        enabled: !sheet.busy
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: sourceButton.accent
                        onClicked: sheet.choose(sourceButton.modelData)
                    }
                }
            }

            ToolLabel {
                objectName: "shortcutEditHint"
                theme: sheet.theme
                visible: sheet.source !== null
                text: Edit.pressHint
            }
            Flow {
                objectName: "shortcutEditModifiers"
                visible: sheet.source !== null
                Layout.fillWidth: true
                spacing: 8
                Accessible.role: Accessible.Grouping
                Accessible.name: "함께 누를 키"
                Repeater {
                    model: Edit.modifierNames
                    TouchButton {
                        id: chip
                        required property string modelData
                        readonly property bool on: sheet.held[modelData] === true
                        objectName: "shortcutEditModifier_" + modelData
                        theme: sheet.theme
                        text: modelData
                        label: modelData + " 키와 함께 누르기"
                        accent: chip.on
                        enabled: !sheet.busy
                        Accessible.role: Accessible.CheckBox
                        Accessible.checkable: true
                        Accessible.checked: chip.on
                        onClicked: sheet.toggle(chip.modelData)
                    }
                }
            }
            TouchButton {
                id: keyButton
                objectName: "shortcutEditKey"
                theme: sheet.theme
                visible: sheet.source !== null
                Layout.fillWidth: true
                accent: sheet.listening
                enabled: !sheet.busy
                text: sheet.listening ? "키를 하나 눌러 주세요 (Esc: 그만두기)"
                    : sheet.key !== "" ? "누른 키: " + Edit.chordText(sheet.key) + " (다시 고르기)" : "키 누르기"
                label: sheet.key !== "" ? "나머지 키 다시 고르기, 지금 " + Edit.chordText(sheet.key) : "나머지 키 누르기"
                onClicked: sheet.listen()
            }
            ToolLabel {
                objectName: "shortcutEditPressNote"
                theme: sheet.theme
                visible: text.length > 0
                text: sheet.pressNote
                Accessible.role: Accessible.AlertMessage
            }
            ToolLabel {
                objectName: "shortcutEditPreview"
                theme: sheet.theme
                heading: true
                visible: sheet.source !== null
                text: sheet.target !== "" ? "새 키: " + Edit.chordText(sheet.target)
                    : sheet.heldText !== "" ? "새 키: " + sheet.heldText + " + (아직 누르지 않은 키)"
                    : "새 키: (아직 누르지 않은 키)"
            }
            ToolLabel {
                objectName: "shortcutEditProblem"
                theme: sheet.theme
                visible: text.length > 0
                text: sheet.problem
                Accessible.role: Accessible.AlertMessage
            }

            ToolLabel {
                objectName: "shortcutEditConflict"
                theme: sheet.theme
                visible: sheet.taken !== null && sheet.problem === ""
                text: sheet.taken !== null ? Edit.conflictText(sheet.takenLabel) : ""
                Accessible.role: Accessible.AlertMessage
            }
            Group {
                objectName: "shortcutEditTakeOverGroup"
                theme: sheet.theme
                visible: sheet.taken !== null && sheet.problem === ""
                ListRow {
                    objectName: "shortcutEditTakeOver"
                    theme: sheet.theme
                    toggle: true
                    divider: false
                    text: "그래도 이 키로 바꾸기"
                    note: "‘" + sheet.takenLabel + "’ 동작은 키가 없어져요."
                    current: sheet.takeOver
                    enabled: !sheet.busy
                    onClicked: sheet.takeOver = !sheet.takeOver
                }
            }

            ToolLabel {
                objectName: "shortcutEditBusy"
                theme: sheet.theme
                visible: sheet.busy
                text: "바꾸는 중이에요…"
            }
            ToolLabel {
                objectName: "shortcutEditMessage"
                theme: sheet.theme
                visible: text.length > 0 && !sheet.busy
                text: sheet.message
                Accessible.role: Accessible.AlertMessage
            }
            Flow {
                objectName: "shortcutEditActions"
                Layout.fillWidth: true
                Layout.topMargin: 4
                spacing: 8
                TouchButton {
                    id: applyButton
                    objectName: "shortcutEditApply"
                    theme: sheet.theme
                    visible: sheet.source !== null
                    strong: true
                    text: "적용"
                    label: sheet.target !== "" ? "새 키 " + Edit.chordText(sheet.target) + " 적용" : "새 키 적용"
                    enabled: sheet.ready
                    disabledReason: sheet.busy ? "바꾸는 중이에요." : sheet.key === "" ? "키를 하나 눌러 주세요."
                        : sheet.problem !== "" ? sheet.problem
                        : sheet.taken !== null ? "다른 동작이 쓰는 키예요. 그래도 바꾸려면 스위치를 켜 주세요." : ""
                    onClicked: sheet.apply()
                    // The keys were read again and this combination turned out to be
                    // taken: the keyboard must not be left on nothing.
                    onActiveFocusChanged: if (!activeFocus && !enabled && !sheet.busy) Qt.callLater(sheet.reclaimFocus)
                }
                TouchButton {
                    id: cancelButton
                    objectName: "shortcutEditCancel"
                    theme: sheet.theme
                    text: "취소"
                    label: "키 바꾸기 취소"
                    enabled: !sheet.busy
                    onClicked: sheet.cancelRequested()
                }
                TouchButton {
                    id: resetButton
                    objectName: "shortcutEditReset"
                    theme: sheet.theme
                    visible: sheet.resetKeys.length > 0
                    symbol: "edit-undo"
                    text: "기본값으로"
                    label: "‘" + sheet.label + "’ 키를 기본값으로 되돌리기"
                    enabled: !sheet.busy
                    onClicked: sheet.resetRequested()
                }
            }
        }
    }
}
