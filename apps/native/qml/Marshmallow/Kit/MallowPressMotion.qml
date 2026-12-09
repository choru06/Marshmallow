import QtQuick
import "../../../../../companion-shell/motion.js" as Motion
import "../../../../../companion-shell/PointerPullLogic.js" as Pull
import "MallowContact.js" as Contact

// Paint-only shared pressure track. The actual Qt hostControl keeps its fixed
// input rectangle, keyboard semantics and accessibility state.
QtObject {
    id: motion
    required property var theme
    required property Item hostControl
    objectName: "mallowPressMotion"
    property bool pressed: false
    property bool active: true
    property bool tactile: false
    property bool hovered: false
    readonly property bool spatial: theme.motionSpatial === true
    readonly property real target: pressed && active && spatial ? 1 : 0
    property real progress: 0
    property bool initialized: false
    readonly property real gloss: Contact.strength(theme.glossStrength)
    readonly property real texture: Contact.strength(theme.textureStrength)
    readonly property bool rimAllowed: Contact.allowed(active, spatial, tactile,
        theme.materialEffectsAllowed === true, hostControl ? hostControl.width : 0,
        hostControl ? hostControl.height : 0, gloss, texture)
    property point contactPosition: Qt.point(0.5, 0.5)
    readonly property var rimPose: Pull.contactRimPose(contactPosition.x, contactPosition.y,
        rimPress, rimLift, gloss, texture)
    function resetContact() { contactPosition = Qt.point(0.5, 0.5); }
    function recordContact(x, y) {
        if (!rimAllowed || !hostControl) return;
        const p = Contact.position(x, y, hostControl.width, hostControl.height);
        contactPosition = Qt.point(p.x, p.y);
    }
    // The host owns the passive observer. Reparenting a handler from a
    // QtObject during construction crashes Qt 6.12 before the control exists.
    required property PointHandler contactHandler
    onPressedChanged: if (pressed && !contactHandler.active) resetContact()
    readonly property real hoverTarget: rimAllowed && hovered && !pressed ? 1 : 0
    property real hoverProgress: 0
    readonly property real rimPress: rimAllowed ? Math.max(0, Math.min(1, progress)) : 0
    readonly property real rimLift: rimAllowed ? Math.max(Math.max(0, Math.min(1, hoverProgress)), Math.max(0, Math.min(1, -progress * 2))) * (1 - rimPress) : 0
    readonly property var response: Motion.pressResponsePose(theme.pressResponse,
        spatial ? 1 - theme.pressedScale : 0, spatial ? progress : 0, 0)
    readonly property real scaleX: response.scaleX
    readonly property real scaleY: response.scaleY
    readonly property real rotation: response.rotation
    readonly property real y: spatial ? Math.max(-6, Math.min(6, theme.pressDepth * progress + response.lift)) : 0

    function retarget(immediate) {
        if (!initialized) return;
        clock.stop();
        const time = pressed ? theme.pressMs : theme.releaseMs;
        if (immediate || !active || !spatial || !time || Math.abs(progress-target) < 0.0001) {
            progress = target;
            return;
        }
        clock.duration = time;
        clock.easing.bezierCurve = (pressed ? theme.pressCurve : theme.releaseCurve)
            || [1/3, 1, 2/3, 1, 1, 1];
        clock.to = target;
        clock.start();
    }
    function retargetHover(immediate) {
        if (!initialized) return;
        hoverClock.stop();
        const time = hoverTarget > 0 ? theme.pressMs : theme.releaseMs;
        if (immediate || !rimAllowed || !time || Math.abs(hoverProgress - hoverTarget) < 0.0001) {
            hoverProgress = hoverTarget;
            return;
        }
        hoverClock.duration = time;
        hoverClock.to = hoverTarget;
        hoverClock.start();
    }
    function settle() { retarget(true); retargetHover(true); }
    Component.onCompleted: { initialized = true; settle(); }
    onTargetChanged: retarget(false)
    onHoverTargetChanged: retargetHover(false)
    onRimAllowedChanged: if (!rimAllowed) { resetContact(); retargetHover(true); }
    onActiveChanged: if (!active) { resetContact(); settle(); }
    onThemeChanged: settle()
    property NumberAnimation hoverClock: NumberAnimation {
        target: motion; property: "hoverProgress"
        // Light is an effects track: it must not overshoot or flash.
        easing.type: Easing.OutCubic
    }
    property NumberAnimation clock: NumberAnimation {
        target: motion; property: "progress"
    }
}
