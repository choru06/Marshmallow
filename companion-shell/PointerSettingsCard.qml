// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import "PointerSettingsLogic.js" as Logic

// Mouse and touchpad settings of the native Marshmallow session. The values
// live in the user's compositor.toml; standalone/pointer_settings.py reads
// and edits only those keys and reloads the compositor. A change that can
// leave the pointer hard to use (swapped buttons, tap to click off, an
// extreme speed) stays only when "유지" is pressed within ten seconds: the
// helper itself puts the old values back otherwise, also when this card or
// the whole shell goes away.
//
// The settings are those of every device or, once the compositor lists the
// connected touchpads and mice, of one of them: the helper then reads and
// edits that device's own [[input_device]] entry (--device NAME). What the
// device does not set itself is shown as every device has it and says so.
// Without such a list the card is about every device only.
ColumnLayout {
    id: card
    required property var theme
    // True while the card is opened on screen.
    property bool requested: false
    property string script: Quickshell.shellPath("standalone/pointer_settings.py")
    property bool ready: false
    readonly property bool active: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    // Logic.state() of the last read, then of every change the helper reported.
    property var known: null
    property string message: ""
    // The connected touchpads and mice (Logic.deviceList); empty until they are known.
    property var devices: []
    // The device whose settings are asked for; "" is every device.
    property string device: ""
    // The device `known` is about. A read is on its way while the two differ.
    readonly property string viewing: Logic.deviceOf(known)
    // The device the running read was started for.
    property string readFor: ""
    // Said when the chosen device is not connected any more.
    property string notice: ""
    readonly property bool choosing: devices.length > 0
    // The settings that have a row: one device shows only what it can take.
    readonly property var offered: Logic.offeredKeys(devices, viewing)
    // A `set` or `reset` helper was started and has not been settled yet.
    property bool changing: false
    // It said how the change ended.
    property bool concluded: false
    property bool failed: false
    // Its process ended; its last line may still be on the way.
    property bool exited: false
    // The answer to a pending change is sent once.
    property bool decisionSent: false
    // What was asked for, shown at once until the helper says what is true.
    property var asked: null
    property var guard: []
    property double deadline: 0
    property int remaining: 0
    readonly property bool deciding: remaining > 0
    readonly property bool busy: reader.running || changing
    readonly property bool editable: active && !busy && viewing === device && Logic.editable(known)
    readonly property string blocked: Logic.reasonText(known)
    // The control that asked; focus returns to it after the question is gone.
    property Item origin: null
    property bool focusBack: false
    spacing: 8

    function shown(key) {
        if (asked !== null && asked[key] !== undefined) return asked[key];
        return known !== null ? known.values[key] : Logic.defaults[key];
    }
    function offers(key) { return offered.indexOf(key) >= 0; }
    function refresh() {
        if (!active || busy) return false;
        const command = Logic.command(script, "get", null, "", device);
        if (command && reader.start(command)) {
            readFor = device;
            return true;
        }
        known = null;
        message = "설정을 읽지 못했어요. 닫았다가 다시 열어 주세요.";
        return false;
    }
    // Which touchpads and mice are connected. Asked again while the card is
    // open, so one that is plugged in or pulled out is noticed.
    function refreshDevices() {
        if (!active || lister.running) return false;
        const command = Logic.command(script, "devices", null, "");
        return command !== null && lister.start(command);
    }
    function listed(result) {
        if (!active) return;
        const list = Logic.deviceList(result);
        // Not told this time: what was known stays.
        if (list === null) return;
        // The same list keeps its buttons, and the keyboard its place on them.
        if (!Logic.sameDevices(devices, list)) devices = list;
        // A change that is running ends first; settle() looks again.
        if (!changing) followChoice();
    }
    // Back to every device when the chosen one is not connected any more.
    function followChoice() {
        if (device === "" || Logic.deviceNamed(devices, device) !== null) return false;
        device = "";
        notice = "고른 기기가 연결되어 있지 않아서 모든 기기 설정을 보여 드려요.";
        // A read for that device may still be on its way; it asks again when it ends.
        Qt.callLater(card.refresh);
        return true;
    }
    function choose(name) {
        if (!active || changing || name === device) return false;
        if (name !== "" && Logic.deviceNamed(devices, name) === null) return false;
        device = name;
        notice = "";
        message = "";
        // While an earlier read is running this one waits for it (see reader).
        refresh();
        return true;
    }
    function begin(verb, request, control) {
        if (!editable) return false;
        const command = Logic.command(script, verb, request, known.revision, device);
        if (!command) return false;
        message = "";
        concluded = false;
        failed = false;
        exited = false;
        decisionSent = false;
        guard = [];
        deadline = 0;
        remaining = 0;
        origin = control || focusedControl();
        focusBack = false;
        // Every device goes to the defaults at once. What one device follows
        // after its own settings are gone is only known from the helper.
        asked = verb !== "reset" ? request : device === "" ? Logic.defaults : null;
        changing = true;
        worker.command = command;
        worker.running = true;
        launchCheck.restart();
        watchdog.restart();
        return true;
    }
    function change(key, value, control) {
        const request = Logic.change(known, key, value);
        return request !== null && begin("set", request, control);
    }
    function reset(control) { return device === "" && Logic.differs(known) && begin("reset", null, control); }
    // For one device: its own settings go and it follows every device again.
    function clear(control) { return device !== "" && Logic.hasOverrides(known) && begin("reset", null, control); }
    function dismiss() {
        // Focus must not stay on a button that is about to go away.
        if (revertButton.activeFocus || keepButton.activeFocus) focusBack = true;
        deadline = 0;
        remaining = 0;
    }
    // Where the keyboard is inside this card: the slider and the choice keep
    // their focus on a part of their own.
    function focusedControl() {
        const focused = Window.activeFocusItem;
        for (let node = focused; node; node = node.parent)
            if (node === card) return focused;
        return null;
    }
    function restoreFocus() {
        if (!focusBack || !editable) return;
        focusBack = false;
        // A reset or a removal leaves its own button with nothing to do; stay close to it.
        const targets = [origin, resetButton, clearButton, handRow, scrollRow];
        for (let i = 0; i < targets.length; ++i) {
            const target = targets[i];
            if (target && target.visible && target.enabled) {
                target.forceActiveFocus(Qt.OtherFocusReason);
                return;
            }
        }
    }
    // Later: the controls become available in the same pass as this change.
    onEditableChanged: if (editable && focusBack) Qt.callLater(card.restoreFocus)
    // "유지" counts only while the countdown is shown; anything else puts the old values back.
    function answer(keep) {
        if (!changing || exited || !worker.running || decisionSent
                || (keep && (!deciding || Date.now() >= deadline))) return false;
        // Latch before writing: a late pending line cannot ask again.
        decisionSent = true;
        dismiss();
        try { worker.write(keep ? "KEEP\n" : "REVERT\n"); }
        catch (_) { message = "답을 전하지 못했어요. 잠시 뒤 원래 설정으로 돌아가요."; }
        return true;
    }
    function take(line) {
        if (!changing || concluded) return;
        const event = Logic.event(line);
        if (!event) return;
        // A line about another device, or about every device, is not this change's.
        if (event.snapshot && Logic.deviceOf(event.snapshot) !== device) return;
        if (event.kind === "pending") {
            if (exited || decisionSent || deadline !== 0) return;
            known = Logic.merged(known, event);
            asked = null;
            // Nobody is looking at the question any more.
            if (!active) {
                answer(false);
                return;
            }
            guard = event.guard;
            deadline = Date.now() + event.seconds * 1000;
            remaining = event.seconds;
            // Enter or Space on the focused button must be the safe answer.
            Qt.callLater(() => {
                if (card.deciding && !card.decisionSent) revertButton.forceActiveFocus(Qt.OtherFocusReason);
            });
            return;
        }
        dismiss();
        decisionSent = true;
        concluded = true;
        failed = event.kind === "failed";
        known = Logic.merged(known, event);
        asked = null;
        message = Logic.outcomeText(event);
        if (exited) settle();
    }
    // The helper's process ended. Its last line can arrive a moment later.
    function finished() {
        if (!changing || exited) return;
        exited = true;
        launchCheck.stop();
        watchdog.stop();
        dismiss();
        decisionSent = true;
        if (concluded) settle();
        else drain.restart();
    }
    function settle() {
        if (!changing) return;
        drain.stop();
        const told = concluded && !failed;
        if (!concluded) message = Logic.failureText("");
        asked = null;
        exited = false;
        changing = false;
        // The slider keeps what the hand left; show what is in effect.
        speedRow.reconcile();
        // The chosen device went away meanwhile: every device is read instead.
        if (followChoice()) return;
        // After anything but a reported success the file is read again.
        if (!told) Qt.callLater(card.refresh);
    }
    onActiveChanged: {
        if (!ready) return;
        if (active) {
            refresh();
            refreshDevices();
            return;
        }
        message = "";
        notice = "";
        if (changing) answer(false);
    }
    Component.onCompleted: {
        ready = true;
        refresh();
        refreshDevices();
    }

    BridgeProcess {
        id: reader
        objectName: "pointerReader"
        timeoutMs: 15000
        onFinished: result => {
            if (!card.active) return;
            // Another device was chosen while this read was on its way.
            if (card.readFor !== card.device) {
                Qt.callLater(card.refresh);
                return;
            }
            const seen = Logic.state(result);
            // A reply about another device than the one asked for is not used.
            const usable = seen !== null && Logic.deviceOf(seen) === card.device;
            card.known = usable ? seen : null;
            if (!usable) card.message = "설정을 읽지 못했어요. 닫았다가 다시 열어 주세요.";
            speedRow.reconcile();
        }
    }
    // The list has a helper of its own, so it never delays a read or a change.
    // It stays below the reader, which is the card's first helper process.
    BridgeProcess {
        id: lister
        objectName: "pointerDeviceLister"
        timeoutMs: 15000
        onFinished: result => card.listed(result)
    }
    Timer {
        objectName: "pointerDevicePoll"
        interval: 5000
        repeat: true
        running: card.ready && card.active
        onTriggered: card.refreshDevices()
    }
    Process {
        id: worker
        objectName: "pointerWorker"
        stdinEnabled: true
        stdout: SplitParser {
            onRead: line => card.take(line)
        }
        onExited: (code, status) => card.finished()
    }
    // A helper that could not start only reports that it is not running.
    Timer {
        id: launchCheck
        interval: 1000
        onTriggered: if (card.changing && !worker.running) card.finished()
    }
    // The helper bounds every step itself; this only covers one that hangs.
    // On SIGTERM it puts a pending change back before it ends.
    Timer {
        id: watchdog
        property bool signaled: false
        interval: 45000
        repeat: true
        onRunningChanged: if (running) signaled = false
        onTriggered: {
            if (!card.changing || card.exited) {
                stop();
            } else if (!signaled && worker.running) {
                signaled = true;
                worker.signal(15);
            } else {
                // It did not end by itself: it must not outlive the next change.
                if (worker.running) worker.signal(9);
                card.finished();
            }
        }
    }
    Timer {
        id: drain
        interval: 500
        onTriggered: card.settle()
    }
    Timer {
        interval: 200
        repeat: true
        running: card.remaining > 0
        onTriggered: {
            const left = Math.max(0, Math.ceil((card.deadline - Date.now()) / 1000));
            if (left === 0) card.dismiss();
            else card.remaining = left;
        }
    }

    ToolLabel {
        objectName: "pointerDeviceHeading"
        theme: card.theme
        heading: true
        visible: card.choosing
        text: "설정할 기기"
    }
    ColumnLayout {
        objectName: "pointerDeviceChooser"
        Layout.fillWidth: true
        visible: card.choosing
        spacing: 4
        Repeater {
            // "모든 기기" first, then each connected touchpad and mouse.
            model: card.choosing ? Logic.choices(card.devices) : []
            TouchButton {
                id: choice
                required property var modelData
                required property int index
                readonly property string device: choice.modelData.name
                readonly property bool current: card.device === choice.device
                objectName: "pointerDeviceChoice" + choice.index
                theme: card.theme
                Layout.fillWidth: true
                plain: !choice.current
                accent: choice.current
                text: Logic.choiceText(choice.modelData)
                label: Logic.choiceLabel(choice.modelData)
                Accessible.role: Accessible.RadioButton
                Accessible.checkable: true
                Accessible.checked: choice.current
                enabled: card.active && !card.changing
                disabledReason: "바꾸는 중이에요."
                onClicked: card.choose(choice.device)
            }
        }
    }
    ToolLabel {
        objectName: "pointerDeviceNotice"
        theme: card.theme
        visible: text.length > 0
        text: card.notice
        Accessible.role: Accessible.AlertMessage
    }
    ToolLabel {
        objectName: "pointerSettingsWaiting"
        theme: card.theme
        visible: card.known === null && card.message === ""
        text: "확인하는 중이에요…"
    }
    ToolLabel {
        objectName: "pointerSettingsBlocked"
        theme: card.theme
        visible: text.length > 0
        text: card.blocked
        Accessible.role: Accessible.AlertMessage
    }

    // One device has its name above; the two headings are for every device.
    ToolLabel {
        objectName: "pointerTouchpadHeading"
        theme: card.theme
        heading: true
        visible: card.known !== null && card.viewing === ""
        text: "터치패드"
    }
    Group {
        objectName: "pointerTouchpadGroup"
        theme: card.theme
        visible: card.known !== null && (card.offers("tap_to_click") || card.offers("natural_scroll")
            || card.offers("disable_while_typing") || card.offers("touchpad_gestures"))
        ListRow {
            id: tapRow
            objectName: "pointerTapToClick"
            theme: card.theme
            toggle: true
            visible: card.offers("tap_to_click")
            divider: card.offers("natural_scroll") || card.offers("disable_while_typing")
                || card.offers("touchpad_gestures")
            text: "탭으로 클릭"
            note: Logic.rowNote(card.known, "tap_to_click", "패드를 가볍게 두드려 클릭해요.")
            current: card.shown("tap_to_click") === true
            enabled: card.editable
            onClicked: card.change("tap_to_click", !current, tapRow)
        }
        ListRow {
            id: scrollRow
            objectName: "pointerNaturalScroll"
            theme: card.theme
            toggle: true
            visible: card.offers("natural_scroll")
            divider: card.offers("disable_while_typing") || card.offers("touchpad_gestures")
            text: "자연스러운 스크롤"
            note: Logic.rowNote(card.known, "natural_scroll", "손가락을 움직이는 쪽으로 내용이 따라와요.")
            current: card.shown("natural_scroll") === true
            enabled: card.editable
            onClicked: card.change("natural_scroll", !current, scrollRow)
        }
        ListRow {
            id: typingRow
            objectName: "pointerDisableWhileTyping"
            theme: card.theme
            toggle: true
            visible: card.offers("disable_while_typing")
            divider: card.offers("touchpad_gestures")
            text: "입력하는 동안 터치패드 끄기"
            note: Logic.rowNote(card.known, "disable_while_typing", "글자를 칠 때 손바닥이 닿아도 포인터가 움직이지 않아요.")
            current: card.shown("disable_while_typing") === true
            enabled: card.editable
            onClicked: card.change("disable_while_typing", !current, typingRow)
        }
        ListRow {
            id: gestureRow
            objectName: "pointerTouchpadGestures"
            theme: card.theme
            toggle: true
            // The gestures are the session's: they are set for every device only.
            visible: card.offers("touchpad_gestures")
            divider: false
            text: "여러 손가락 제스처"
            note: Logic.sourceNote(card.known, "touchpad_gestures", "세 손가락이나 네 손가락으로 쓸어 작업 공간을 바꿔요.")
            current: card.shown("touchpad_gestures") === true
            enabled: card.editable
            onClicked: card.change("touchpad_gestures", !current, gestureRow)
        }
    }

    ToolLabel {
        objectName: "pointerMouseHeading"
        theme: card.theme
        heading: true
        visible: card.known !== null && card.viewing === ""
        text: "마우스와 포인터"
    }
    Group {
        objectName: "pointerMouseGroup"
        theme: card.theme
        visible: card.known !== null && (card.offers("left_handed") || card.offers("accel_speed")
            || card.offers("accel_profile"))
        ListRow {
            id: handRow
            objectName: "pointerLeftHanded"
            theme: card.theme
            toggle: true
            visible: card.offers("left_handed")
            divider: card.offers("accel_speed") || card.offers("accel_profile")
            text: "왼손잡이용 버튼"
            note: Logic.rowNote(card.known, "left_handed", "왼쪽 버튼과 오른쪽 버튼의 역할을 바꿔요.")
            current: card.shown("left_handed") === true
            enabled: card.editable
            onClicked: card.change("left_handed", !current, handRow)
        }
        AdjustRow {
            id: speedRow
            objectName: "pointerSpeed"
            theme: card.theme
            visible: card.offers("accel_speed")
            divider: card.offers("accel_profile")
            // The row has no line of its own for whose setting this is.
            title: Logic.rowTitle(card.known, "accel_speed", "포인터 속도")
            keyName: "pointerSpeed"
            value: card.shown("accel_speed")
            minimum: -1
            maximum: 1
            increment: Logic.speedStep
            formatValue: Logic.speedLabel
            enabled: card.editable
            onSettled: amount => card.change("accel_speed", amount, null)
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 16
            Layout.rightMargin: 16
            Layout.topMargin: 10
            Layout.bottomMargin: 12
            visible: card.offers("accel_profile")
            spacing: 6
            ToolLabel {
                objectName: "pointerAccelProfileTitle"
                theme: card.theme
                text: Logic.sourceNote(card.known, "accel_profile",
                                       Logic.rowTitle(card.known, "accel_profile", "빠르게 움직일 때 포인터가 가는 거리"))
            }
            Segmented {
                objectName: "pointerAccelProfile"
                Layout.fillWidth: true
                theme: card.theme
                label: "빠르게 움직일 때 포인터가 가는 거리"
                current: card.shown("accel_profile")
                options: [["adaptive", "더 멀리"], ["flat", "같은 비율로"]]
                enabled: card.editable
                onChosen: value => card.change("accel_profile", value, null)
            }
        }
    }
    ToolLabel {
        objectName: "pointerNothingOffered"
        theme: card.theme
        visible: card.known !== null && card.offered.length === 0
        text: "이 기기에는 여기서 바꿀 수 있는 항목이 없어요."
    }
    TouchButton {
        id: resetButton
        objectName: "pointerReset"
        theme: card.theme
        Layout.fillWidth: true
        visible: card.known !== null && card.viewing === ""
        text: "기본값으로 되돌리기"
        enabled: card.editable && Logic.differs(card.known)
        disabledReason: card.busy ? "바꾸는 중이에요." : card.blocked !== "" ? card.blocked : "이미 기본값이에요."
        onClicked: card.reset(resetButton)
    }
    // One device has no defaults of its own: without its settings it follows every device.
    TouchButton {
        id: clearButton
        objectName: "pointerClearDevice"
        theme: card.theme
        Layout.fillWidth: true
        visible: card.known !== null && card.viewing !== ""
        text: "이 기기 설정 지우기"
        enabled: card.editable && Logic.hasOverrides(card.known)
        disabledReason: card.busy ? "바꾸는 중이에요." : card.blocked !== "" ? card.blocked
            : "이 기기에 따로 정한 설정이 없어요."
        onClicked: card.clear(clearButton)
    }
    // Below the controls: focus brings the buttons into view from underneath,
    // which keeps the question above them on screen too.
    Group {
        objectName: "pointerDecision"
        theme: card.theme
        visible: card.deciding
        ColumnLayout {
            Layout.fillWidth: true
            Layout.margins: 12
            spacing: 8
            ToolLabel {
                objectName: "pointerDecisionText"
                theme: card.theme
                heading: true
                // Said once; the seconds below are not announced one by one.
                text: Logic.guardText(card.guard) + " 쓸 수 있으면 유지를 눌러 주세요. 누르지 않으면 원래대로 돌아가요."
                Accessible.role: Accessible.AlertMessage
            }
            ToolLabel {
                objectName: "pointerDecisionCountdown"
                theme: card.theme
                text: card.remaining + "초 남았어요."
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TouchButton {
                    id: revertButton
                    objectName: "pointerRevert"
                    theme: card.theme
                    Layout.fillWidth: true
                    text: "되돌리기"
                    label: "바꾼 설정 되돌리기"
                    onClicked: card.answer(false)
                }
                TouchButton {
                    id: keepButton
                    objectName: "pointerKeep"
                    theme: card.theme
                    Layout.fillWidth: true
                    accent: true
                    text: "유지"
                    label: "바꾼 설정 유지"
                    onClicked: card.answer(true)
                }
            }
        }
    }
    ToolLabel {
        objectName: "pointerSettingsMessage"
        theme: card.theme
        visible: text.length > 0
        text: card.message
        Accessible.role: Accessible.AlertMessage
    }
    ToolLabel {
        objectName: "pointerSettingsUnset"
        theme: card.theme
        visible: text.length > 0
        text: Logic.unsetNote(card.known, card.offered)
    }
    ToolLabel {
        objectName: "pointerSettingsScope"
        theme: card.theme
        visible: card.known !== null
        text: Logic.scopeNote(card.known, card.devices)
    }
}
