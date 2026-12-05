import QtQuick
import "../../../../../companion-shell/motion.js" as Motion

// Paint-only shared pressure track. The actual Qt control keeps its fixed
// input rectangle, keyboard semantics and accessibility state.
QtObject {
    id: motion
    required property var theme
    property bool pressed: false
    readonly property bool spatial: theme.motionSpatial === true
    readonly property real target: pressed && spatial ? 1 : 0
    property real progress: 0
    property bool initialized: false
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
        if (immediate || !spatial || !time || Math.abs(progress-target) < 0.0001) {
            progress = target;
            return;
        }
        clock.duration = time;
        clock.easing.bezierCurve = (pressed ? theme.pressCurve : theme.releaseCurve)
            || [1/3, 1, 2/3, 1, 1, 1];
        clock.to = target;
        clock.start();
    }
    Component.onCompleted: { initialized = true; retarget(true); }
    onTargetChanged: retarget(false)
    onThemeChanged: retarget(true)
    property NumberAnimation clock: NumberAnimation {
        target: motion; property: "progress"
    }
}
