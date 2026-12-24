// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "KeyboardAccessLogic.js" as Logic

// Sticky keys, bounce keys, slow keys and mouse keys of the native Marshmallow
// session, and the switch that makes Right Alt the Hangul (한/영) key. The
// first four live in the [accessibility] table of the user's compositor.toml
// and the last in [keyboard]; standalone/keyboard_access_settings.py reads
// and edits only those five keys and reloads the compositor. None of them can
// leave the keyboard unusable (slow keys from this slider asks for a second
// at most, and a key held that long still types; mouse keys take the numeric
// keypad only; the Hangul key switch changes Right Alt alone), so a change is
// not asked about again: it is applied, and one line says how it went.
ColumnLayout {
    id: card
    required property var theme
    // True while the card is opened on screen.
    property bool requested: false
    property string script: Quickshell.shellPath("standalone/keyboard_access_settings.py")
    property bool ready: false
    readonly property bool active: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    // Logic.state() of the last read, then of every change the helper reported.
    property var known: null
    property string message: ""
    // What was asked for, shown at once until the helper says what is true.
    property var asked: null
    readonly property bool changing: writer.running
    readonly property bool busy: reader.running || writer.running
    readonly property bool editable: active && !busy && Logic.editable(known)
    readonly property string blocked: Logic.reasonText(known)
    // The control that asked. Its row is unavailable while the helper runs;
    // the keyboard gets its place back afterwards.
    property Item origin: null
    property int originReason: Qt.OtherFocusReason
    property bool focusBack: false
    // From a change that failed until the file has been asked for again.
    property bool stale: false
    spacing: 8

    function shown(key) {
        if (asked !== null && asked[key] !== undefined) return asked[key];
        return known !== null ? known.values[key] : Logic.defaults[key];
    }
    function refresh() {
        stale = false;
        if (!active || busy) return false;
        const command = Logic.command(script, "get", null, "");
        if (command && reader.start(command)) return true;
        known = null;
        message = "설정을 읽지 못했어요. 닫았다가 다시 열어 주세요.";
        return false;
    }
    // Where the keyboard is inside this card: the slider keeps its focus on a
    // part of its own.
    function focusedControl() {
        const focused = Window.activeFocusItem;
        for (let node = focused; node; node = node.parent)
            if (node === card) return focused;
        return null;
    }
    function begin(verb, request, control) {
        if (!editable) return false;
        const command = Logic.command(script, verb, request, known.revision);
        if (!command) return false;
        // Read before the helper starts: starting it makes the rows unavailable,
        // and an unavailable row no longer has the keyboard.
        const from = control || focusedControl();
        const held = from !== null && from.activeFocus === true;
        const reason = held && typeof from.focusReason === "number" ? from.focusReason : Qt.OtherFocusReason;
        message = "";
        asked = verb === "reset" ? Logic.defaults : request;
        origin = from;
        originReason = reason;
        focusBack = held;
        if (writer.start(command)) return true;
        focusBack = false;
        asked = null;
        message = Logic.failureText("");
        return false;
    }
    function change(key, value, control) {
        const request = Logic.change(known, key, value);
        return request !== null && begin("set", request, control);
    }
    function reset(control) { return Logic.differs(known) && begin("reset", null, control); }
    // The helper's one reply, as Logic.outcome() read it.
    function conclude(result) {
        const applied = result.kind === "applied";
        if (applied) known = Logic.merged(known, result);
        asked = null;
        message = Logic.outcomeText(result);
        // A slider keeps what the hand left; show what is in effect.
        bounceRow.reconcile();
        slowRow.reconcile();
        // After anything but a reported success the file is read again. The
        // rows are unavailable once more while that runs; the keyboard gets
        // its place back when it is over.
        if (applied) return;
        stale = true;
        Qt.callLater(card.refresh);
    }
    function restoreFocus() {
        if (!focusBack || !editable || stale) return;
        focusBack = false;
        // The keyboard has moved on to another control: leave it there.
        const now = Window.activeFocusItem;
        if (now && now !== origin && now.activeFocusOnTab === true) return;
        // A reset leaves its own button with nothing to do; stay close to it.
        const target = origin && origin.visible && origin.enabled ? origin : stickyRow;
        if (!target.visible || !target.enabled) return;
        // A control that is available again is handed the keyboard by itself,
        // but not the way it was held: the focus ring of someone using the
        // keyboard would be gone. Let go first, so it is taken as it was.
        if (target.activeFocus && target.focusReason !== originReason) target.focus = false;
        target.forceActiveFocus(originReason);
    }
    // Later: the controls become available in the same pass as this change.
    onEditableChanged: if (editable && focusBack) Qt.callLater(card.restoreFocus)
    onActiveChanged: {
        if (!ready) return;
        if (active) {
            refresh();
            return;
        }
        message = "";
        // Nobody is looking: opening the card again must not move the keyboard.
        focusBack = false;
    }
    Component.onCompleted: {
        ready = true;
        refresh();
    }

    BridgeProcess {
        id: reader
        objectName: "keyboardAccessReader"
        timeoutMs: 15000
        onFinished: result => {
            if (!card.active) return;
            const seen = Logic.state(result);
            card.known = seen;
            if (!seen) card.message = "설정을 읽지 못했어요. 닫았다가 다시 열어 주세요.";
            bounceRow.reconcile();
            slowRow.reconcile();
        }
    }
    // `set` or `reset`: one reply, then it ends. The helper bounds every step
    // itself (checking the file, waiting for the reload); this only covers
    // one that hangs.
    BridgeProcess {
        id: writer
        objectName: "keyboardAccessWriter"
        timeoutMs: 30000
        onFinished: result => card.conclude(Logic.outcome(result))
    }
    // A slider's range can grow for a long interval that is already in the
    // file. Whichever of the range and the value arrives first, the thumb
    // ends on the value.
    Connections {
        target: bounceRow
        function onMaximumChanged() { Qt.callLater(bounceRow.reconcile); }
    }
    Connections {
        target: slowRow
        function onMaximumChanged() { Qt.callLater(slowRow.reconcile); }
    }

    ToolLabel {
        objectName: "keyboardAccessWaiting"
        theme: card.theme
        visible: card.known === null && card.message === ""
        text: "확인하는 중이에요…"
    }
    ToolLabel {
        objectName: "keyboardAccessBlocked"
        theme: card.theme
        visible: text.length > 0
        text: card.blocked
        Accessible.role: Accessible.AlertMessage
    }

    Group {
        objectName: "keyboardAccessGroup"
        theme: card.theme
        visible: card.known !== null
        ListRow {
            id: stickyRow
            objectName: "keyboardAccessSticky"
            theme: card.theme
            toggle: true
            text: "고정 키"
            note: Logic.sourceNote(card.known, "sticky_keys", "Shift·Ctrl·Alt 같은 키를 누른 채로 있지 않아도 돼요.")
            current: card.shown("sticky_keys") === true
            enabled: card.editable
            onClicked: card.change("sticky_keys", !current, stickyRow)
        }
        AdjustRow {
            id: bounceRow
            objectName: "keyboardAccessBounce"
            theme: card.theme
            title: "같은 키 다시 누름 무시"
            keyName: "keyboardAccessBounce"
            value: card.shown("bounce_keys_ms")
            minimum: 0
            // One second, or as far as a longer interval that is already in the file.
            maximum: Logic.bounceMaximum(card.known !== null ? card.known.values.bounce_keys_ms : 0)
            increment: Logic.bounceStep
            formatValue: Logic.bounceLabel
            enabled: card.editable
            onSettled: amount => card.change("bounce_keys_ms", amount, null)
        }
        AdjustRow {
            id: slowRow
            objectName: "keyboardAccessSlow"
            theme: card.theme
            title: "길게 눌러야 입력"
            keyName: "keyboardAccessSlow"
            value: card.shown("slow_keys_ms")
            minimum: 0
            // One second, or as far as a longer hold time that is already in the file.
            maximum: Logic.slowMaximum(card.known !== null ? card.known.values.slow_keys_ms : 0)
            increment: Logic.slowStep
            formatValue: Logic.slowLabel
            enabled: card.editable
            onSettled: amount => card.change("slow_keys_ms", amount, null)
        }
        ListRow {
            id: mouseRow
            objectName: "keyboardAccessMouse"
            theme: card.theme
            toggle: true
            text: "마우스 키"
            note: Logic.sourceNote(card.known, "mouse_keys", "숫자 키패드로 포인터를 움직이고 클릭해요.")
            current: card.shown("mouse_keys") === true
            enabled: card.editable
            onClicked: card.change("mouse_keys", !current, mouseRow)
        }
        ListRow {
            id: hangulRow
            objectName: "keyboardAccessHangul"
            theme: card.theme
            toggle: true
            text: "오른쪽 Alt를 한/영 키로 쓰기"
            note: Logic.sourceNote(card.known, "right_alt_hangul", "한/영 키를 눌러도 한글로 바뀌지 않는 키보드에서 켜요.")
            current: card.shown("right_alt_hangul") === true
            divider: false
            // [keyboard] written in a way the helper does not edit: said on the row.
            enabled: card.editable && Logic.settable(card.known, "right_alt_hangul")
            onClicked: card.change("right_alt_hangul", !current, hangulRow)
        }
    }
    ToolLabel {
        objectName: "keyboardAccessStickyHelp"
        theme: card.theme
        visible: card.known !== null
        text: "고정 키를 켜면 Shift 같은 키를 한 번 누를 때 다음 키 하나까지 눌린 것으로 쳐요. 두 번 누르면 고정되고, 세 번째에 풀려요. 무엇이 눌려 있는지는 화면 위쪽에 작게 보여요."
    }
    ToolLabel {
        objectName: "keyboardAccessBounceHelp"
        theme: card.theme
        visible: card.known !== null
        text: Logic.sourceNote(card.known, "bounce_keys_ms",
            "같은 키를 뗀 뒤 정한 시간 안에 다시 누르면 무시해요. 손이 떨려 키가 두 번 눌릴 때 도움이 돼요. 키를 꾹 눌러 반복하는 입력은 그대로예요.")
    }
    ToolLabel {
        objectName: "keyboardAccessSlowHelp"
        theme: card.theme
        visible: card.known !== null
        text: Logic.sourceNote(card.known, "slow_keys_ms",
            "키를 정한 시간만큼 누르고 있어야 입력돼요. 스치듯 잘못 눌린 키는 무시해요. Shift 같은 키와 단축키에도 똑같이 적용되고, 화면 자판은 기다리지 않아요.")
    }
    ToolLabel {
        objectName: "keyboardAccessMouseHelp"
        theme: card.theme
        visible: card.known !== null
        text: "마우스 키를 켜면 숫자 키패드가 숫자 대신 포인터를 움직여요. 5 둘레의 여덟 키로 움직이고, 꾹 누르면 빨라져요. 5는 클릭, +는 두 번 클릭, 0은 누른 채 끌기, .은 놓기예요. /, *, -로 왼쪽·가운데·오른쪽 버튼을 골라요."
    }
    ToolLabel {
        objectName: "keyboardAccessHangulHelp"
        theme: card.theme
        visible: card.known !== null
        text: "한/영 키가 오른쪽 Alt로 동작하는 키보드가 많아요. 켜면 오른쪽 Alt가 한/영 키가 되어 한글 입력기가 한영 전환에 써요. 그동안 오른쪽 Alt는 Alt로 쓸 수 없고, 왼쪽 Alt는 그대로예요."
    }
    TouchButton {
        id: resetButton
        objectName: "keyboardAccessReset"
        theme: card.theme
        Layout.fillWidth: true
        visible: card.known !== null
        text: "기본값으로"
        label: "키보드 접근성 설정을 기본값으로"
        enabled: card.editable && Logic.differs(card.known)
        disabledReason: card.busy ? "바꾸는 중이에요." : card.blocked !== "" ? card.blocked : "이미 기본값이에요."
        onClicked: card.reset(resetButton)
    }
    ToolLabel {
        objectName: "keyboardAccessMessage"
        theme: card.theme
        visible: text.length > 0
        text: card.message
        Accessible.role: Accessible.AlertMessage
    }
}
