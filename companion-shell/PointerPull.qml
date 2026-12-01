import QtQuick
import "design.js" as Design

// Observe the button's fixed input area while only its painted contents move.
Item {
    id: pull
    required property Item control
    required property var theme
    required property bool pressed
    readonly property real limit: Math.min(4, theme.travel * theme.motionStrength / 3)
    readonly property bool available: control && control.enabled && control.visible && theme.motionEnabled && limit > 0
    readonly property point offset: Qt.point(displacement.x * fraction, displacement.y * fraction)
    property point displacement: Qt.point(0, 0)
    property real fraction: 1
    property bool tracking: false

    function reset() {
        rebound.stop();
        tracking = false;
        displacement = Qt.point(0, 0);
        fraction = 1;
    }
    function follow() {
        if (!tracking || !pressed || !available) return;
        const dx = pointer.point.scenePosition.x - pointer.point.scenePressPosition.x;
        const dy = pointer.point.scenePosition.y - pointer.point.scenePressPosition.y;
        const scale = limit / (14 + Math.hypot(dx, dy));
        displacement = Qt.point(dx * scale, dy * scale);
    }
    function release() {
        if (!tracking) return;
        tracking = false;
        if (available && (displacement.x !== 0 || displacement.y !== 0))
            rebound.restart();
        else
            reset();
    }
    onAvailableChanged: if (!available) reset()
    onPressedChanged: {
        if (pressed) follow();
        else if (tracking) Qt.callLater(() => {
            // A flick or exit can cancel the control while the point is still down.
            if (tracking && pointer.active && !pressed) reset();
        });
    }

    PointHandler {
        id: pointer
        parent: pull.control
        target: null
        enabled: pull.available
        acceptedButtons: Qt.LeftButton
        onGrabChanged: (transition, point) => {
            if (transition === PointerDevice.GrabPassive) {
                pull.reset();
                pull.tracking = true;
            } else if (transition === PointerDevice.UngrabPassive) {
                pull.release();
            } else if (transition === PointerDevice.CancelGrabPassive) {
                pull.reset();
            }
        }
        onPointChanged: pull.follow()
        onCanceled: pull.reset()
    }
    Connections {
        target: pull.control
        ignoreUnknownSignals: true
        function onCanceled() { pull.reset(); }
        function onActiveFocusChanged() { if (!pull.control.activeFocus) pull.reset(); }
    }
    Connections {
        target: pull.control ? pull.control.Window.window : null
        function onActiveChanged() { if (!target.active) pull.reset(); }
    }
    NumberAnimation {
        id: rebound
        target: pull
        property: "fraction"
        from: 1
        to: 0
        duration: pull.theme.duration(Design.releaseMs)
        easing.type: Easing.OutBack
        easing.overshoot: Design.overshoot * pull.theme.motionStrength
        onFinished: pull.reset()
    }
}
