// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "InputCheckLogic.js" as Logic

ColumnLayout {
    id: card
    required property var theme
    property bool requested: false
    property bool armed: false
    property var observation: Logic.fresh()
    property int sessionGeneration: 0
    readonly property var coverage: Logic.coverage(observation)
    function newSession() {
        sessionGeneration = sessionGeneration === 2147483647 ? 0 : sessionGeneration + 1;
        observation = Logic.fresh();
    }
    readonly property bool testing: requested && visible && enabled && armed
    spacing: 8
    Layout.fillWidth: true
    onRequestedChanged: if (!requested) stop()
    onVisibleChanged: if (!visible) stop()
    onEnabledChanged: if (!enabled) stop()

    function stop(restoreFocus) {
        armed = false;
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
    function keyId(key) {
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
        if (!testing || !testPad.activeFocus) return;
        const id = keyId(event.key);
        if (!id) return;
        if (!down) {
            if (!observation.held.includes(id)) return;
            observation = Logic.keyUp(observation,id,event.isAutoRepeat);
            event.accepted = true;
            return;
        }
        // Keep shortcuts and navigation outside the fixed test keys intact.
        const mods = event.modifiers & ~Qt.KeypadModifier;
        const permitted = id === "shift" ? Qt.ShiftModifier
            : id === "ctrl" ? Qt.ControlModifier : id === "alt" ? Qt.AltModifier : Qt.NoModifier;
        if ((mods & ~permitted) !== 0) return;
        observation = Logic.keyDown(observation,id,event.isAutoRepeat);
        event.accepted = true;
    }
    function recordClick(button) {
        if (!testing) return;
        const id = button === Qt.LeftButton ? "left-click" : button === Qt.RightButton ? "right-click"
            : button === Qt.MiddleButton ? "middle-click" : button === Qt.BackButton ? "back-click"
            : button === Qt.ForwardButton ? "forward-click" : "";
        observation = Logic.observePointer(observation,id);
    }
    function recordWheel(event) {
        event.accepted = false;
        if (!testing) return;
        const directions = Logic.wheelDirections(event.angleDelta.x,event.angleDelta.y,event.pixelDelta.x,event.pixelDelta.y);
        if (!directions.length) return;
        observation = Logic.observePointers(observation, directions);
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
        onActiveFocusChanged: if (!activeFocus) card.observation = Logic.releaseKeys(card.observation)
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
        MouseArea {
            objectName: "inputCheckPointer"
            anchors.fill: parent
            acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton | Qt.BackButton | Qt.ForwardButton
            property int pressedGeneration: -1
            property int pressedButton: Qt.NoButton
            onPressed: event => {
                pressedGeneration = card.testing ? card.sessionGeneration : -1;
                pressedButton = event.button;
            }
            onCanceled: { pressedGeneration = -1; pressedButton = Qt.NoButton; }
            onClicked: event => {
                const valid = Logic.contactValid(pressedGeneration, card.sessionGeneration,
                    card.testing, pressedButton === event.button);
                pressedGeneration = -1;
                pressedButton = Qt.NoButton;
                if (!valid) return;
                testPad.forceActiveFocus(Qt.MouseFocusReason);
                card.recordClick(event.button);
            }
            onWheel: event => card.recordWheel(event)
        }
    }
    ToolLabel {
        objectName: "inputCheckSummary"
        theme: card.theme
        visible: card.testing
        text: qsTr("키 %1/%2 · 포인터 %3/%4 확인").arg(card.observation.seen.length)
            .arg(Logic.keys.length).arg(card.observation.pointer.length).arg(Logic.pointer.length)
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
            width: parent.width * parent.fraction
            x: card.LayoutMirroring.enabled ? parent.width - width : 0
            height: parent.height
            radius: Math.min(height, width) / 2
            color: card.theme.berry
            visible: width > 0
            Accessible.ignored: true
        }
    }
    ToolLabel {
        theme: card.theme
        heading: true
        visible: card.testing
        text: qsTr("키보드")
    }
    CoverageTrack {
        objectName: "inputCheckKeyboardCoverage"
        visible: card.testing
        fraction: card.coverage.keys
        spoken: qsTr("키보드 확인 %1/%2").arg(card.observation.seen.length).arg(Logic.keys.length)
    }
    GridLayout {
        Layout.fillWidth: true
        visible: card.testing
        columns: width >= 460 && card.theme.typeScale.control <= 18 ? 3 : 2
        uniformCellWidths: true
        rowSpacing: 4
        columnSpacing: 4
        Repeater {
            model: [{id:"a",label:"A"},{id:"left",label:"←"},{id:"right",label:"→"},
                {id:"up",label:"↑"},{id:"down",label:"↓"},{id:"space",label:"Space"},
                {id:"enter",label:"Enter"},{id:"backspace",label:"Backspace"},{id:"shift",label:"Shift"},
                {id:"ctrl",label:"Ctrl"},{id:"alt",label:"Alt"},{id:"delete",label:"Delete"},
                {id:"home",label:"Home"},{id:"end",label:"End"},{id:"page-up",label:"Page Up"},
                {id:"page-down",label:"Page Down"}]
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
            {id:"forward-click",label:qsTr("앞으로 가기 버튼")}]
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
        text: qsTr("미확인은 고장을 뜻하지 않습니다. 운영체제 단축키, 입력기, 터치패드 및 장치 종류에 따라 일부 입력은 전달되지 않을 수 있습니다. Tab으로 영역을 벗어나거나 Esc로 제어 센터를 닫을 수 있습니다.")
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
