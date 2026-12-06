import QtQuick
import QtQuick.Controls

// The small painted grip has a full-size target and a keyboard/tap alternative.
Button {
    id: handle
    required property var theme
    property int direction: 1
    // Counteract only the painted sheet feedback; the input target stays fixed.
    property point feedbackOffset: Qt.point(0, 0)
    property bool pointerMoved: false
    // The grip stretches with the sheet it belongs to: the same motion recipe.
    MotionStyle { id: motion; theme: handle.theme; channel: "sheet" }
    readonly property bool moving: motion.spatial
    readonly property alias gesture: swipe
    signal dismissed()
    implicitWidth: 176
    implicitHeight: 48
    padding: 0
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.Button
    Accessible.name: direction > 0 ? "아래로 밀어 닫기" : "위로 밀어 닫기"
    Accessible.description: "누르거나 Enter 키를 눌러도 닫을 수 있습니다."
    onClicked: if (!pointerMoved) dismissed()
    // Qt's Button answers only Space here; Return and keypad Enter close too,
    // as the description says. A held key closes once.
    Keys.onPressed: event => {
        pointerMoved = false;
        event.accepted = false;
        if (event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter) return;
        if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return;
        event.accepted = true;
        if (!event.isAutoRepeat && enabled) dismissed();
    }
    Accessible.onPressAction: dismissed()
    background: Rectangle {
        radius: height / 2
        color: handle.visualFocus || handle.down ? handle.theme.tint : "transparent"
    }
    contentItem: Item {
        Rectangle {
            objectName: "sheetGrip"
            anchors.horizontalCenter: parent.horizontalCenter
            y: swipe.active && handle.moving ? 8 : Math.round((parent.height - height) / 2)
            width: swipe.active && handle.moving ? 44 + 20 * Math.min(1, swipe.progress) : 44
            height: 5
            radius: height / 2
            color: swipe.active || handle.visualFocus ? handle.theme.berry : handle.theme.secondary
            opacity: swipe.active || handle.visualFocus ? 1 : 0.5
            // Tracks the finger 1:1 while held; on release the stretch settles
            // back from wherever it was instead of snapping to rest.
            Behavior on width {
                enabled: handle.moving && !swipe.active && motion.duration("enter") > 0
                NumberAnimation {
                    duration: motion.duration("enter")
                    easing.type: motion.easing("enter")
                    easing.bezierCurve: motion.bezierCurve("enter")
                }
            }
            Behavior on y {
                enabled: handle.moving && !swipe.active && motion.duration("enter") > 0
                NumberAnimation {
                    duration: motion.duration("enter")
                    easing.type: motion.easing("enter")
                    easing.bezierCurve: motion.bezierCurve("enter")
                }
            }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 4
            visible: swipe.active
            text: swipe.awaitingHold ? "잠시 유지" : swipe.releaseCandidate !== 0 ? "놓아서 닫기" : handle.direction > 0 ? "아래로 밀어 닫기" : "위로 밀어 닫기"
            color: handle.theme.berry
            font.family: handle.theme.fontFamily
            font.pixelSize: handle.theme.typeScale.caption
        }
    }
    ToolTip.visible: hovered && !swipe.active
    ToolTip.delay: 700
    ToolTip.text: Accessible.name
    PointHandler {
        target: null
        acceptedButtons: Qt.LeftButton
        onActiveChanged: if (active) handle.pointerMoved = false
        onPointChanged: {
            if (active && Math.hypot(point.scenePosition.x - point.scenePressPosition.x,
                                     point.scenePosition.y - point.scenePressPosition.y) > 12)
                handle.pointerMoved = true;
        }
    }
    SwipeGesture {
        id: swipe
        visualSmoothing: motion.resolved.gestureVelocitySmoothing
        distanceSensitivity: motion.resolved.gestureDistanceSensitivity
        flickSensitivity: motion.resolved.gestureFlickSensitivity
        deviceFactors: motion.resolved.gestureDeviceFactors
        holdDuration: motion.resolved.gestureHoldDuration
        anchors.fill: parent
        z: 1
        transform: Translate { x: -handle.feedbackOffset.x; y: -handle.feedbackOffset.y }
        axis: Qt.Vertical
        direction: handle.direction
        commitDistance: 88
        minimumFlickDistance: 32
        onCommitted: handle.dismissed()
    }
}
