// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "InputCheckLogic.js" as Logic

ColumnLayout {
    id: card
    required property var theme
    property bool requested: false
    property bool armed: false
    property string keyGroup: "basic"
    readonly property var groupOptions: [
        {id:"basic", label:qsTr("기본 키")},
        {id:"letters", label:qsTr("영문 A–Z")},
        {id:"numbers", label:qsTr("숫자 · 숫자패드")},
        {id:"functions", label:qsTr("기능 키 F1–F12")}
    ]
    readonly property var keyRows: Logic.keyTargets(keyGroup).map(id => ({id:id,label:card.keyLabel(id)}))
    // A held physical source and its displayed observation are one state.
    // A synchronous observer may reset the session during publication.
    property var keyState: ({observation: Logic.fresh(), sources: []})
    // Direct alias notification, not a computed binding: a synchronous
    // observer may reset the entire session while either value is published.
    QtObject {
        id: publishedKeys
        property var observation: Logic.fresh()
        property var sources: []
    }
    readonly property alias observation: publishedKeys.observation
    // Only accepted held test keys, never text or key history.
    readonly property alias heldKeySources: publishedKeys.sources
    function publishKeyState(nextObservation, nextSources) {
        if (keyState.observation === nextObservation && keyState.sources === nextSources) return;
        const next = {observation: nextObservation, sources: nextSources};
        keyState = next;
        if (keyState !== next) return;
        if (publishedKeys.observation !== next.observation)
            publishedKeys.observation = next.observation;
        if (keyState !== next) return;
        if (publishedKeys.sources !== next.sources)
            publishedKeys.sources = next.sources;
    }
    property var touchObservation: Logic.freshTouch()
    property var penObservation: []
    property int sessionGeneration: 0
    readonly property bool windowActive: !card.Window.window || card.Window.window.active
    // Invalidate held contacts without erasing already observed results.
    function retireContacts() {
        sessionGeneration = sessionGeneration === 2147483647 ? 0 : sessionGeneration + 1;
        releaseHeldKeys();
        touchObservation = Logic.clearTouch(touchObservation);
    }
    function releaseHeldKeys() {
        const current = keyState;
        const next = Logic.releaseKeys(current.observation);
        if (current.sources.length || next !== current.observation)
            publishKeyState(next, []);
    }
    onWindowActiveChanged: if (!windowActive && testing) retireContacts()
    function recordTouch(phase, points) {
        if (!testing || !windowActive) return;
        touchObservation = Logic.touchPhase(touchObservation, phase, points);
    }
    function recordPen(kind, pressure) {
        if (testing && windowActive) penObservation = Logic.observePen(penObservation, kind, pressure);
    }
    readonly property var coverage: Logic.coverage(observation, keyGroup)
    function newSession() {
        retireContacts();
        publishKeyState(Logic.fresh(), []);
        touchObservation = Logic.freshTouch();
        penObservation = [];
    }
    property bool summaryCopied: false
    // Only an actual exported count change invalidates the copy receipt.
    // Live movement and held-state changes do not change the report.
    readonly property string summaryText: buildSummary()
    onSummaryTextChanged: summaryCopied = false
    readonly property bool summaryReady: testing && (observation.seen.length > 0 || observation.pointer.length > 0
        || touchObservation.seen.length > 0 || penObservation.length > 0)
    readonly property bool testing: requested && visible && enabled && armed
    spacing: 8
    Layout.fillWidth: true
    onRequestedChanged: if (!requested) stop()
    onVisibleChanged: if (!visible) stop()
    onEnabledChanged: if (!enabled) stop()

    function buildSummary() {
        if (!summaryReady) return "";
        const counts = Logic.summaryCounts(observation);
        const lines = [qsTr("Marshmallow 입력 점검 요약 (개수만)"),
            qsTr("전체 키 %1/%2").arg(counts.keyboard.seen).arg(counts.keyboard.total)];
        for (const option of groupOptions) {
            const group = counts[option.id];
            lines.push(qsTr("%1 %2/%3").arg(option.label).arg(group.seen).arg(group.total));
        }
        lines.push(qsTr("포인터 %1/%2").arg(counts.pointer.seen).arg(counts.pointer.total));
        const devices = Logic.deviceSummary(touchObservation, penObservation);
        lines.push(qsTr("터치 %1/%2 · 최대 동시 접촉 %3").arg(devices.touch.seen).arg(devices.touch.total).arg(devices.touch.peak));
        lines.push(qsTr("펜 %1/%2").arg(devices.pen.seen).arg(devices.pen.total));
        lines.push(qsTr("미확인은 고장을 뜻하지 않습니다."));
        return lines.join("\n");
    }
    function copySummary() {
        const report = summaryText;
        if (report === "") return false;
        Quickshell.clipboardText = report;
        summaryCopied = true;
        return true;
    }

    function stop(restoreFocus) {
        armed = false;
        keyGroup = "basic";
        newSession();
        if (testPad && testPad.activeFocus) testPad.focus = false;
        if (restoreFocus === true && requested && visible && enabled && startButton)
            startButton.forceActiveFocus(Qt.TabFocusReason);
    }
    function start() {
        if (!requested || !visible || !enabled || !testPad) return false;
        newSession();
        armed = true;
        testPad.forceActiveFocus(Qt.TabFocusReason);
        return true;
    }
    function selectGroup(group) {
        if (!testing || !Logic.keyTargets(group).length) return false;
        if (keyGroup !== group) {
            releaseHeldKeys();
            keyGroup = group;
        }
        testPad.forceActiveFocus(Qt.TabFocusReason);
        return true;
    }
    function keyLabel(id) {
        switch (id) {
        case "left": return "←";
        case "right": return "→";
        case "up": return "↑";
        case "down": return "↓";
        case "space": return "Space";
        case "enter": return "Enter";
        case "backspace": return "Backspace";
        case "shift": return "Shift";
        case "ctrl": return "Ctrl";
        case "alt": return "Alt";
        case "delete": return "Delete";
        case "home": return "Home";
        case "end": return "End";
        case "page-up": return "Page Up";
        case "page-down": return "Page Down";
        default: return id.startsWith("num-") ? qsTr("숫자패드 %1").arg(id.slice(4)) : id.toUpperCase();
        }
    }
    function keyId(key, modifiers) {
        if (keyGroup === "letters") {
            return key >= Qt.Key_A && key <= Qt.Key_Z ? String.fromCharCode(97 + key - Qt.Key_A) : "";
        }
        if (keyGroup === "numbers") {
            return key >= Qt.Key_0 && key <= Qt.Key_9
                ? ((modifiers & Qt.KeypadModifier) ? "num-" : "") + String(key - Qt.Key_0) : "";
        }
        if (keyGroup === "functions") {
            return key >= Qt.Key_F1 && key <= Qt.Key_F12 ? "f" + (key - Qt.Key_F1 + 1) : "";
        }
        switch (key) {
        case Qt.Key_A: return "a";
        case Qt.Key_Left: return "left";
        case Qt.Key_Right: return "right";
        case Qt.Key_Up: return "up";
        case Qt.Key_Down: return "down";
        case Qt.Key_Space: return "space";
        case Qt.Key_Return:
        case Qt.Key_Enter: return "enter";
        case Qt.Key_Backspace: return "backspace";
        case Qt.Key_Shift: return "shift";
        case Qt.Key_Control: return "ctrl";
        case Qt.Key_Alt: return "alt";
        case Qt.Key_Delete: return "delete";
        case Qt.Key_Home: return "home";
        case Qt.Key_End: return "end";
        case Qt.Key_PageUp: return "page-up";
        case Qt.Key_PageDown: return "page-down";
        default: return "";
        }
    }
    function handleKey(event,down) {
        event.accepted = false;
        if (!testing || !windowActive || !testPad.activeFocus) return;
        const source = Logic.keySource(event.nativeScanCode,event.key,
            (event.modifiers & Qt.KeypadModifier) !== 0);
        let id = keyId(event.key,event.modifiers);
        if (down && id) {
            // Keep shortcuts and navigation outside the fixed test keys intact.
            const mods = event.modifiers & ~Qt.KeypadModifier;
            const permitted = id === "shift" ? Qt.ShiftModifier
                : id === "ctrl" ? Qt.ControlModifier : id === "alt" ? Qt.AltModifier : Qt.NoModifier;
            if ((mods & ~permitted) !== 0) id = "";
        }
        // The original accepted physical press owns its repeats/release,
        // even if modifiers or the logical key change. New shortcuts are
        // still rejected as test targets and left to the normal UI.
        const current = keyState;
        const next = Logic.keyContact(current.observation,current.sources,source,id,down,event.isAutoRepeat,keyGroup);
        event.accepted = next.accepted;
        publishKeyState(next.observation, next.sources);
    }
    function recordClick(button) {
        if (!testing || !windowActive) return;
        const id = button === Qt.LeftButton ? "left-click" : button === Qt.RightButton ? "right-click"
            : button === Qt.MiddleButton ? "middle-click" : button === Qt.BackButton ? "back-click"
            : button === Qt.ForwardButton ? "forward-click" : "";
        const current = keyState;
        publishKeyState(Logic.observePointer(current.observation,id), current.sources);
    }
    function recordDoubleClick(button) {
        if (!testing || !windowActive || button !== Qt.LeftButton) return;
        const current = keyState;
        publishKeyState(Logic.observePointer(Logic.observePointer(current.observation,"left-click"),"double-click"), current.sources);
    }
    function recordWheel(event) {
        event.accepted = false;
        if (!testing || !windowActive) return;
        const directions = Logic.wheelDirections(event.angleDelta.x,event.angleDelta.y,event.pixelDelta.x,event.pixelDelta.y);
        if (!directions.length) return;
        const current = keyState;
        publishKeyState(Logic.observePointers(current.observation, directions), current.sources);
        event.accepted = true;
    }

    ToolLabel {
        theme: card.theme
        text: qsTr("테스트 영역에서 지정된 키를 누르거나 마우스를 클릭·스크롤해 보세요. 전달된 입력만 확인하며, 결과는 저장하지 않습니다.")
    }
    TouchButton {
        id: startButton
        objectName: "inputCheckStart"
        theme: card.theme
        Layout.fillWidth: true
        accent: !card.testing
        text: card.testing ? qsTr("테스트 끝내기") : qsTr("입력 테스트 시작")
        onClicked: {
            if (card.testing) card.stop(true);
            else card.start();
        }
    }
    ToolChoice {
        id: groupChoice
        objectName: "inputCheckGroup"
        theme: card.theme
        label: qsTr("키보드 테스트 종류")
        model: card.groupOptions
        visible: card.testing
        currentIndex: card.groupOptions.findIndex(option => option.id === card.keyGroup)
        onActivated: index => card.selectGroup(card.groupOptions[index].id)
    }
    Rectangle {
        id: testPad
        objectName: "inputCheckPad"
        Layout.fillWidth: true
        implicitHeight: Math.max(96, instructions.implicitHeight + 24)
        visible: card.testing
        enabled: card.testing
        activeFocusOnTab: card.testing
        radius: Math.min(card.theme.radius, height/2)
        color: card.theme.paper
        border.color: activeFocus || card.theme.highContrast === true ? card.theme.berry : card.theme.stroke
        border.width: activeFocus || card.theme.highContrast === true ? 2 : 1
        Accessible.role: Accessible.Client
        Accessible.name: qsTr("입력 테스트 영역")
        Accessible.description: instructions.text
        Accessible.focusable: true
        onActiveFocusChanged: if (!activeFocus) card.releaseHeldKeys()
        Keys.onPressed: event => card.handleKey(event,true)
        Keys.onReleased: event => card.handleKey(event,false)
        Text {
            id: instructions
            anchors.centerIn: parent
            width: Math.max(1,parent.width-24)
            text: testPad.activeFocus ? qsTr("여기에 키 입력 · 클릭 · 스크롤")
                : qsTr("키보드 테스트를 계속하려면 이 영역에 포커스를 두세요.")
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            font.family: card.theme.fontFamily
            font.pixelSize: card.theme.typeScale.control
            color: card.theme.ink
            Accessible.ignored: true
        }
        Item {
            objectName: "inputCheckPointer"
            anchors.fill: parent
            // Classify the event as delivered by Qt; do not interpret a
            // touchscreen or stylus tap as evidence of a mouse click.
            TapHandler {
                id: mouseTap
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton | Qt.BackButton | Qt.ForwardButton
                gesturePolicy: TapHandler.ReleaseWithinBounds
                enabled: card.testing && card.windowActive
                property int pressedGeneration: -1
                property int lastLeftGeneration: -1
                property bool doubleEligible: false
                onPressedChanged: if (pressed) pressedGeneration = card.sessionGeneration
                onCanceled: {
                    pressedGeneration = -1;
                    lastLeftGeneration = -1;
                    doubleEligible = false;
                }
                onTapped: (point, button) => {
                    const valid = Logic.contactValid(pressedGeneration, card.sessionGeneration,
                        card.testing && card.windowActive, !!point.device && (point.device.type === PointerDevice.Mouse
                            || point.device.type === PointerDevice.TouchPad));
                    pressedGeneration = -1;
                    doubleEligible = valid && button === Qt.LeftButton && lastLeftGeneration === card.sessionGeneration;
                    lastLeftGeneration = valid && button === Qt.LeftButton ? card.sessionGeneration : -1;
                    if (!valid) return;
                    testPad.forceActiveFocus(Qt.MouseFocusReason);
                    card.recordClick(button);
                }
                // Qt emits doubleTapped after tapped. Require both taps to
                // belong to this session, not a tap before a reset.
                onDoubleTapped: (point, button) => {
                    if (doubleEligible && lastLeftGeneration === card.sessionGeneration)
                        card.recordDoubleClick(button);
                    doubleEligible = false;
                }
            }
            WheelHandler {
                target: null
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                enabled: card.testing && card.windowActive
                onWheel: event => card.recordWheel(event)
            }
        }
    }
    // Explicit touch-only target. Its gesture grab is local to this pad;
    // the rest of the page remains scrollable. No contact history is retained.
    ToolLabel {
        theme: card.theme
        heading: true
        visible: card.testing
        text: qsTr("터치 · 다중 접촉")
    }
    Rectangle {
        id: touchPad
        objectName: "inputCheckTouchPad"
        Layout.fillWidth: true
        implicitHeight: Math.max(180, touchHint.implicitHeight + 24)
        visible: card.testing
        enabled: card.testing && card.windowActive
        clip: true
        radius: Math.min(card.theme.radius, height/2)
        color: card.theme.paper
        border.width: card.theme.highContrast === true ? 2 : 1
        border.color: card.theme.stroke
        readonly property int contactCount: card.touchObservation.contacts.length
        Accessible.role: Accessible.Client
        Accessible.name: qsTr("다중 터치 입력 확인 영역")
        Accessible.description: touchHint.text
        onEnabledChanged: if (!enabled) card.touchObservation = Logic.clearTouch(card.touchObservation)
        onWidthChanged: card.touchObservation = Logic.clearTouch(card.touchObservation)
        onHeightChanged: card.touchObservation = Logic.clearTouch(card.touchObservation)
        MultiPointTouchArea {
            anchors.fill: parent
            mouseEnabled: false
            minimumTouchPoints: 1
            maximumTouchPoints: 10
            onPressed: points => card.recordTouch("down", points)
            onUpdated: points => card.recordTouch("move", points)
            onReleased: points => card.recordTouch("up", points)
            onCanceled: card.touchObservation = Logic.clearTouch(card.touchObservation)
            onGestureStarted: gesture => {
                if (touchPad.contactCount > 0) gesture.grab();
            }
        }
        Repeater {
            model: card.touchObservation.contacts
            Rectangle {
                required property var modelData
                width: 40
                height: 40
                radius: 20
                x: modelData.x - width/2
                y: modelData.y - height/2
                color: "transparent"
                border.color: card.theme.berry
                border.width: 2
                Accessible.ignored: true
            }
        }
        Text {
            id: touchHint
            anchors.centerIn: parent
            width: Math.max(1,parent.width-24)
            text: touchPad.contactCount > 0
                ? qsTr("현재 %1개 · 최대 %2개").arg(touchPad.contactCount).arg(card.touchObservation.peak)
                : qsTr("이 영역을 손가락으로 누르고 움직인 뒤 떼어 보세요. 여러 손가락도 검사할 수 있습니다. 스크롤은 영역 밖에서 하세요.")
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            font.family: card.theme.fontFamily
            font.pixelSize: card.theme.typeScale.control
            color: card.theme.ink
            Accessible.ignored: true
        }
    }
    ToolLabel {
        theme: card.theme
        visible: card.testing
        text: qsTr("접촉 %1 · 이동 %2 · 정상 해제 %3 · 동시 접촉 %4")
            .arg(card.touchObservation.seen.includes("contact") ? qsTr("확인") : qsTr("미확인"))
            .arg(card.touchObservation.seen.includes("motion") ? qsTr("확인") : qsTr("미확인"))
            .arg(card.touchObservation.seen.includes("release") ? qsTr("확인") : qsTr("미확인"))
            .arg(card.touchObservation.seen.includes("multi") ? qsTr("확인") : qsTr("미확인"))
            + qsTr(" · 최대 %1개").arg(card.touchObservation.peak)
    }
    // Separate local stylus pad. Never persist paths, IDs or pressure
    // history and never count synthetic mouse events as pen input.
    ToolLabel {
        theme: card.theme
        heading: true
        visible: card.testing
        text: qsTr("펜 · 실시간 입력")
    }
    Rectangle {
        id: penPad
        objectName: "inputCheckPenPad"
        Layout.fillWidth: true
        implicitHeight: Math.max(144, penHint.implicitHeight + 24)
        visible: card.testing
        enabled: card.testing
        clip: true
        radius: Math.min(card.theme.radius, height / 2)
        color: card.theme.paper
        border.width: card.theme.highContrast === true ? 2 : 1
        border.color: card.theme.stroke
        readonly property bool touching: enabled && card.windowActive && penPoint.active
            && penPoint.contactGeneration === card.sessionGeneration
        readonly property bool hovering: enabled && card.windowActive && !touching && penHover.hovered
            && penHover.hoverGeneration === card.sessionGeneration
        readonly property var livePressure: touching ? Logic.penPressure(penPoint.point.pressure) : null
        readonly property string status: touching
            ? (livePressure === null ? qsTr("펜 접촉 · 필압 값 없음") : qsTr("펜 접촉 · 전달된 필압 %1%").arg(livePressure))
            : hovering ? qsTr("펜 호버 확인") : qsTr("펜을 가까이 가져가거나 이 영역에 접촉하세요.")
        Accessible.role: Accessible.Client
        Accessible.name: qsTr("펜 입력 확인 영역")
        Accessible.description: qsTr("펜 호버와 접촉, 전달된 필압을 확인합니다. 입력은 기록하지 않습니다.")
        HoverHandler {
            id: penHover
            enabled: penPad.enabled && card.windowActive
            acceptedDevices: PointerDevice.Stylus | PointerDevice.Airbrush
            property int hoverGeneration: -1
            onHoveredChanged: {
                hoverGeneration = hovered ? card.sessionGeneration : -1;
                if (hovered && !penPoint.active) card.recordPen("hover", null);
            }
        }
        PointHandler {
            id: penPoint
            enabled: penPad.enabled && card.windowActive
            target: null
            acceptedDevices: PointerDevice.Stylus | PointerDevice.Airbrush
            acceptedButtons: Qt.NoButton
            property int contactGeneration: -1
            onActiveChanged: {
                contactGeneration = active ? card.sessionGeneration : -1;
                if (active) card.recordPen("contact", point.pressure);
            }
            onPointChanged: if (penPad.touching) card.recordPen("contact", point.pressure)
            onCanceled: contactGeneration = -1
        }
        Rectangle {
            readonly property point sample: penPad.touching ? penPoint.point.position : penHover.point.position
            visible: penPad.touching || penPad.hovering
            width: penPad.touching && penPad.livePressure !== null ? 16 + penPad.livePressure * 0.24 : 20
            height: width
            radius: width / 2
            x: sample.x - width / 2
            y: sample.y - height / 2
            color: "transparent"
            border.color: card.theme.berry
            border.width: 2
            Accessible.ignored: true
        }
        Text {
            id: penHint
            anchors.centerIn: parent
            width: Math.max(1, parent.width - 24)
            text: penPad.status
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            font.family: card.theme.fontFamily
            font.pixelSize: card.theme.typeScale.control
            color: card.theme.ink
        }
    }
    ToolLabel {
        theme: card.theme
        visible: card.testing
        text: qsTr("펜 호버 %1 · 접촉 %2 · 필압 값 %3").arg(card.penObservation.includes("hover") ? qsTr("확인") : qsTr("미확인"))
            .arg(card.penObservation.includes("contact") ? qsTr("확인") : qsTr("미확인"))
            .arg(card.penObservation.includes("pressure") ? qsTr("확인") : qsTr("미확인"))
    }
    ToolLabel {
        theme: card.theme
        visible: card.testing
        text: qsTr("Qt가 전달한 이벤트 종류만 확인합니다. 합성 이벤트나 드라이버의 마우스 에뮬레이션을 하드웨어와 완전히 구분할 수 없습니다. 필압 값은 센서 지원 여부를 뜻하지 않으며 기울기·팜 리젝션·실제 지연은 이 검사로 판단하지 않습니다.")
    }
    ToolLabel {
        objectName: "inputCheckSummary"
        theme: card.theme
        visible: card.testing
        text: qsTr("선택한 키 %1/%2 · 포인터 %3/%4 확인").arg(Logic.seenCount(card.observation,card.keyGroup))
            .arg(card.keyRows.length).arg(card.observation.pointer.length).arg(Logic.pointer.length)
        Accessible.role: Accessible.StaticText
    }
    component CoverageTrack: Rectangle {
        required property real fraction
        required property string spoken
        Layout.fillWidth: true
        implicitHeight: 8
        radius: height / 2
        color: card.theme.tint
        border.width: card.theme.highContrast === true ? 1 : 0
        border.color: card.theme.berry
        Accessible.role: Accessible.ProgressBar
        Accessible.name: spoken
        Rectangle {
            width: parent.width * Math.max(0,Math.min(1,parent.fraction))
            x: card.LayoutMirroring.enabled ? parent.width - width : 0
            height: parent.height
            radius: Math.min(height, width) / 2
            color: card.theme.berry
            visible: width > 0
            Accessible.ignored: true
        }
    }
    ToolLabel {
        objectName: "inputCheckOverall"
        theme: card.theme
        visible: card.testing
        text: qsTr("전체 키 %1/%2 확인 · 종류를 바꿔도 확인 결과는 유지됩니다.").arg(card.observation.seen.length).arg(Logic.allKeys.length)
    }
    ToolLabel {
        theme: card.theme
        heading: true
        visible: card.testing
        text: qsTr("키보드 · %1").arg(card.groupOptions.find(option => option.id === card.keyGroup)?.label || "")
    }
    CoverageTrack {
        objectName: "inputCheckKeyboardCoverage"
        visible: card.testing
        fraction: card.coverage.keys
        spoken: qsTr("키보드 확인 %1/%2").arg(card.coverage.keySeen).arg(card.coverage.keyTotal)
    }
    GridLayout {
        Layout.fillWidth: true
        visible: card.testing
        columns: width >= 460 && card.theme.typeScale.control <= 18 ? 3 : 2
        uniformCellWidths: true
        rowSpacing: 4
        columnSpacing: 4
        Repeater {
            model: card.testing ? card.keyRows : []
            Rectangle {
                required property var modelData
                objectName: "inputCheckKey-"+modelData.id
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                implicitHeight: keyLabel.implicitHeight + 12
                readonly property bool held: card.observation.held.includes(modelData.id)
                readonly property bool seen: card.observation.seen.includes(modelData.id)
                radius: Math.min(card.theme.radius, height/2)
                color: held ? card.theme.tint : card.theme.card
                border.color: seen ? card.theme.berry : card.theme.stroke
                border.width: held || card.theme.highContrast === true ? 2 : 1
                // The physical key state is immediate; only a narrow,
                // decorative pressed lip conveys depth. No layout motion.
                Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 3
                    height: Math.min(4, parent.height / 4)
                    radius: height / 2
                    visible: parent.held && card.theme.highContrast !== true
                        && card.theme.reduceTransparency !== true
                        && (card.theme.effectiveGraphicsQuality || card.theme.graphicsQuality) !== "simple"
                    color: Qt.rgba(card.theme.ink.r, card.theme.ink.g, card.theme.ink.b, 0.12)
                    Accessible.ignored: true
                }
                Accessible.role: Accessible.StaticText
                Accessible.name: keyLabel.text
                Text {
                    id: keyLabel
                    width: Math.max(1,parent.width-12)
                    anchors.centerIn: parent
                    text: parent.modelData.label + " · " + (parent.held ? qsTr("눌림") : parent.seen ? qsTr("확인") : qsTr("미확인"))
                    wrapMode: Text.WrapAnywhere
                    font.family: card.theme.fontFamily
                    font.pixelSize: card.theme.typeScale.caption
                    color: card.theme.ink
                    Accessible.ignored: true
                }
            }
        }
    }
    ToolLabel {
        theme: card.theme
        heading: true
        visible: card.testing
        text: qsTr("마우스·스크롤")
    }
    CoverageTrack {
        objectName: "inputCheckPointerCoverage"
        visible: card.testing
        fraction: card.coverage.pointer
        spoken: qsTr("포인터 확인 %1/%2").arg(card.observation.pointer.length).arg(Logic.pointer.length)
    }
    Repeater {
        model: [{id:"left-click",label:qsTr("왼쪽 클릭")},{id:"right-click",label:qsTr("오른쪽 클릭")},
            {id:"middle-click",label:qsTr("가운데 클릭")},{id:"wheel-up",label:qsTr("위로 스크롤")},
            {id:"wheel-down",label:qsTr("아래로 스크롤")},{id:"wheel-left",label:qsTr("왼쪽으로 스크롤")},
            {id:"wheel-right",label:qsTr("오른쪽으로 스크롤")},{id:"back-click",label:qsTr("뒤로 가기 버튼")},
            {id:"forward-click",label:qsTr("앞으로 가기 버튼")},{id:"double-click",label:qsTr("왼쪽 더블클릭")}]
        ToolLabel {
            required property var modelData
            objectName: "inputCheckPointer-"+modelData.id
            theme: card.theme
            visible: card.testing
            text: modelData.label + " · " + (card.observation.pointer.includes(modelData.id) ? qsTr("확인") : qsTr("미확인"))
        }
    }
    ToolLabel {
        theme: card.theme
        visible: card.testing
        text: qsTr("미확인은 고장을 뜻하지 않습니다. 영문 키는 영문 입력 상태에서, 숫자패드는 Num Lock을 켠 상태에서 검사하세요. 수정 키를 조합한 단축키와 운영체제가 가로채는 입력은 검사하지 않습니다. Tab으로 영역을 벗어나거나 Esc로 제어 센터를 닫을 수 있습니다.")
    }
    TouchButton {
        objectName: "inputCheckCopySummary"
        theme: card.theme
        Layout.fillWidth: true
        visible: card.testing
        plain: true
        text: qsTr("점검 결과 복사")
        label: qsTr("입력 종류별 확인 개수만 복사")
        enabled: card.summaryReady
        onClicked: card.copySummary()
    }
    ToolLabel {
        theme: card.theme
        visible: card.testing && card.summaryCopied
        text: qsTr("확인 개수만 복사했습니다.")
        Accessible.role: Accessible.AlertMessage
    }
    TouchButton {
        objectName: "inputCheckReset"
        theme: card.theme
        Layout.fillWidth: true
        visible: card.testing
        plain: true
        text: qsTr("결과 초기화")
        onClicked: card.start()
    }
}
