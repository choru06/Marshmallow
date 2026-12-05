import QtQuick
import "design.js" as Design

// Observe the button's fixed input area while only its painted contents move.
Item {
    id: pull
    required property Item control
    required property var theme
    required property bool pressed
    readonly property var hostWindow: control ? control.Window.window : null
    MotionStyle { id: motion; theme: pull.theme; channel: "controls"; onSignatureChanged: if (rebound) pull.reset() }
    readonly property real limit: Math.min(6, motion.follow)
    readonly property bool available: control && control.enabled && control.visible && motion.spatial && limit > 0
    readonly property point offset: Qt.point(displacement.x * fraction, displacement.y * fraction)
    property point displacement: Qt.point(0, 0)
    property real fraction: 1
    property bool tracking: false
    property bool suppressed: false
    // Normalized contact is frozen for the duration of a painted ripple.
    // It contains no absolute coordinates and is never persisted.
    property point contactPosition: Qt.point(0.5, 0.5)

    function reset() {
        rebound.stop();
        tracking = false;
        displacement = Qt.point(0, 0);
        fraction = 1;
    }
    function cancel() {
        suppressed = true;
        reset();
    }
    function follow() {
        // Qt clears the point coordinates before announcing the passive ungrab.
        if (!pointer.active || !tracking || !pressed || !available) return;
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
    onAvailableChanged: if (!available) cancel()
    onPressedChanged: {
        if (pressed) {
            suppressed = false;
            if (!pointer.active) contactPosition = Qt.point(0.5, 0.5);
            follow();
        } else if (tracking) Qt.callLater(() => {
            // A flick or exit can cancel the control while the point is still down.
            if (tracking && pointer.active && !pressed) cancel();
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
                const local = pull.control.mapFromItem(null, point.scenePosition.x, point.scenePosition.y);
                pull.contactPosition = Qt.point(Math.max(0, Math.min(1, local.x / Math.max(1, pull.control.width))),
                    Math.max(0, Math.min(1, local.y / Math.max(1, pull.control.height))));
                pull.suppressed = false;
                pull.tracking = true;
            } else if (transition === PointerDevice.UngrabPassive) {
                pull.release();
            } else if (transition === PointerDevice.CancelGrabPassive) {
                pull.cancel();
            }
        }
        onPointChanged: pull.follow()
        onCanceled: pull.cancel()
    }
    Connections {
        target: pull.control
        ignoreUnknownSignals: true
        function onCanceled() { pull.cancel(); }
        function onActiveFocusChanged() { if (!pull.control.activeFocus) pull.cancel(); }
    }
    Connections {
        target: pull.hostWindow
        function onActiveChanged() { if (pull.hostWindow && !pull.hostWindow.active) pull.cancel(); }
    }
    NumberAnimation {
        id: rebound
        target: pull
        property: "fraction"
        from: 1
        to: 0
        duration: motion.duration("release")
        easing.type: motion.easing("release")
        easing.bezierCurve: motion.bezierCurve("release")
        easing.overshoot: motion.overshoot
        onFinished: pull.reset()
    }
}
