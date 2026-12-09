import QtQuick
import QtQuick.Controls
import "GripGeometry.js" as Geometry

// The small painted grip has a full-size target and a keyboard/tap alternative.
Button {
    id: handle
    required property var theme
    property int direction: 1
    // Counteract only the painted sheet feedback; the input target stays fixed.
    property point feedbackOffset: Qt.point(0, 0)
    property bool pointerMoved: false
    // The grip stretches with the sheet it belongs to: the same motion recipe.
    MotionStyle {
        id: motion
        theme: handle.theme
        channel: "sheet"
        onSignatureChanged: handle.syncGrip(true)
    }
    readonly property bool moving: motion.spatial
    readonly property bool richGrip: presentationActive && theme.highContrast !== true
        && theme.reduceTransparency !== true
        && (theme.effectiveGraphicsQuality || theme.graphicsQuality) !== "simple"
    readonly property real gripGloss: Number.isFinite(theme.glossStrength)
        ? Math.max(0, Math.min(100, theme.glossStrength)) / 100 : 0.6
    property bool gripReady: false
    property real paintedProgress: 0
    property real hintReveal: 0
    readonly property bool presentationActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property string gestureHint: swipe.awaitingHold ? "잠시 유지"
        : swipe.releaseCandidate !== 0 ? "놓아서 닫기"
        : direction > 0 ? "아래로 밀어 닫기" : "위로 밀어 닫기"
    // While held, only the finger writes the pose. After release, one group
    // owns both tracks. A recipe change or a hidden window stops that group.
    function syncGrip(immediate) {
        if (!gripReady) return;
        settle.stop();
        if (!presentationActive) {
            paintedProgress = 0;
            hintReveal = 0;
        } else if (swipe.active) {
            paintedProgress = moving ? swipe.progress : 0;
            hintReveal = 1;
        } else if (immediate || !moving || !motion.duration("settle")) {
            paintedProgress = 0;
            hintReveal = 0;
        } else if (paintedProgress !== 0 || hintReveal !== 0) {
            settle.start();
        }
    }
    Component.onCompleted: { gripReady = true; syncGrip(true); }
    onPresentationActiveChanged: syncGrip(true)
    Connections {
        target: swipe
        function onActiveChanged() { handle.syncGrip(false); }
        function onProgressChanged() { if (swipe.active) handle.syncGrip(true); }
    }
    ParallelAnimation {
        id: settle
        NumberAnimation {
            target: handle; property: "paintedProgress"; to: 0
            duration: motion.duration("settle")
            easing.bezierCurve: motion.bezierCurve("settle")
        }
        NumberAnimation {
            target: handle; property: "hintReveal"; to: 0
            duration: motion.duration("settle")
            easing.bezierCurve: motion.bezierCurve("settle")
        }
    }
    readonly property alias gesture: swipe
    signal dismissed()
    implicitWidth: 176
    implicitHeight: Geometry.requiredHeight(hintMeasure.implicitHeight)
    padding: 0
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.Button
    Accessible.name: direction > 0 ? "아래로 밀어 닫기" : "위로 밀어 닫기"
    Accessible.description: (swipe.active ? gestureHint + ". " : "") + "누르거나 Enter 키를 눌러도 닫을 수 있습니다."
    onClicked: if (!pointerMoved && !swipe.active) dismissed()
    // Qt's Button answers only Space here; Return and keypad Enter close too,
    // as the description says. A held key closes once.
    Keys.onPressed: event => {
        if (!swipe.pressed && !swipe.active) pointerMoved = false;
        event.accepted = false;
        if (event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter) return;
        if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return;
        event.accepted = true;
        if (!event.isAutoRepeat && enabled && !swipe.pressed && !swipe.active) dismissed();
    }
    Accessible.onPressAction: if (enabled && visible && !swipe.pressed && !swipe.active) dismissed()
    background: Rectangle {
        radius: height / 2
        color: handle.visualFocus || handle.down ? handle.theme.tint : "transparent"
    }
    contentItem: Item {
        id: gripContent
        readonly property var layout: Geometry.gripLayout(width, height, gripBar.pose, handle.direction,
            handle.hintReveal, hintMeasure.implicitHeight, swipe.active, handle.presentationActive)
        // The longest direction label reserves wrapped height at the current
        // text scale. Its contents do not change during a held gesture.
        Text {
            id: hintMeasure
            visible: false
            Accessible.ignored: true
            width: Math.max(1, parent.width)
            text: "아래로 밀어 닫기"
            font.family: handle.theme.fontFamily
            font.pixelSize: handle.theme.typeScale.caption
            wrapMode: Text.WrapAnywhere
        }
        Rectangle {
            id: gripBar
            objectName: "sheetGrip"
            readonly property var pose: Geometry.gripPose(handle.moving ? handle.paintedProgress : 0, motion.stretch,
                Math.max(0,parent.width-8), parent.height)
            anchors.horizontalCenter: parent.horizontalCenter
            y: gripContent.layout.y
            width: gripContent.layout.width
            height: gripContent.layout.height
            radius: height / 2
            color: swipe.active || handle.visualFocus ? handle.theme.berry : handle.theme.secondary
            opacity: swipe.active || handle.visualFocus || handle.theme.highContrast === true
                || handle.theme.reduceTransparency === true ? 1 : 0.65
            Accessible.ignored: true
            Rectangle {
                objectName: "sheetGripDiffuseLight"
                readonly property var optics: Geometry.gripOptics(gripBar.width, gripBar.height,
                    handle.paintedProgress, handle.gripGloss, handle.richGrip)
                visible: optics.visible
                x: optics.x; y: optics.y
                width: optics.width; height: optics.height
                radius: height / 2
                color: handle.theme.isDark ? handle.theme.ink : handle.theme.paper
                opacity: optics.opacity
                antialiasing: true
                Accessible.ignored: true
            }
        }
        // Hollow grains mean hold; filled grains mean release. No independent
        // animation or clock can claim readiness before the recognizer does.
        Item {
            objectName: "sheetGripDetent"
            readonly property var pose: Geometry.detentFeedback(parent.width, gripBar.width,
                gripContent.layout.dotsFit, handle.presentationActive && swipe.active,
                swipe.awaitingHold, swipe.releaseCandidate !== 0)
            readonly property bool ready: pose.kind === "ready"
            visible: pose.visible
            width: pose.width
            height: 5
            anchors.horizontalCenter: gripBar.horizontalCenter
            anchors.verticalCenter: gripBar.verticalCenter
            Accessible.ignored: true
            Rectangle {
                objectName: "sheetGripLeftGrain"
                width: 4; height: 4; radius: 2
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                color: parent.ready ? handle.theme.berry : "transparent"
                border.width: parent.ready ? 0 : 1
                border.color: handle.theme.berry
                antialiasing: true
            }
            Rectangle {
                width: 4; height: 4; radius: 2
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                color: parent.ready ? handle.theme.berry : "transparent"
                border.width: parent.ready ? 0 : 1
                border.color: handle.theme.berry
                antialiasing: true
            }
        }
        Text {
            objectName: "sheetGestureHint"
            width: parent.width
            readonly property var placement: Geometry.hintPose(parent.height, implicitHeight,
                gripBar.y, gripBar.height, handle.direction)
            y: placement.y
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WrapAnywhere
            visible: gripContent.layout.hintVisible && placement.fits
            text: handle.gestureHint
            color: handle.theme.berry
            font.family: handle.theme.fontFamily
            font.pixelSize: handle.theme.typeScale.caption
            Accessible.ignored: true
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
