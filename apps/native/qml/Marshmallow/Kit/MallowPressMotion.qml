import QtQuick
import "../../../../../companion-shell/motion.js" as Motion

// Paint-only shared pressure track. The actual Qt control keeps its fixed
// input rectangle, keyboard semantics and accessibility state.
QtObject {
    id: motion
    required property var theme
    property bool pressed: false
    property bool active: true
    property bool tactile: false
    property bool hovered: false
    readonly property bool spatial: theme.motionSpatial === true
    readonly property real target: pressed && active && spatial ? 1 : 0
    property real progress: 0
    property bool initialized: false
    readonly property bool rimAllowed: active && spatial && tactile && theme.materialEffectsAllowed === true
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
    onRimAllowedChanged: if (!rimAllowed) retargetHover(true)
    onActiveChanged: if (!active) settle()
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
