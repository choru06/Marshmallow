import QtQuick
import "../../../../../companion-shell" as Shell

// Native consumers use the same pose, velocity, and effects controller as
// the shell. No Quickshell services or native window ownership are imported.
QtObject {
    id: motion
    required property var theme
    property bool active: true
    // Logical selection and physical presentation are independent. Hiding
    // a window retires the actual writer; it must not change the destination.
    property bool presentationActive: true
    property bool animate: true
    property bool allowReducedFade: true
    readonly property bool running: transition.running
    readonly property bool kineticActive: transition.kineticActive
    readonly property int plannedDuration: transition.plannedDuration
    readonly property var velocity: transition.paintVelocity
    readonly property real x: style.spatial ? transition.poseX : 0
    readonly property real y: style.spatial ? transition.poseY : 0
    readonly property real scale: style.spatial ? Math.max(0.7, Math.min(1.04, transition.poseScale)) : 1
    readonly property real opacity: style.fade ? Math.max(0, Math.min(1, transition.fadeAmount)) : 1
    readonly property var policy: {
        const settings = Object.assign({}, theme.pageMotionSettings || {animationsEnabled: false});
        if (!animate) settings.animationsEnabled = false;
        if (!allowReducedFade && settings.reducedMotion) settings.fades = false;
        return settings;
    }
    readonly property int enterMs: Math.max(style.duration("enter"), style.duration("fade"))
    readonly property int exitMs: Math.max(style.duration("exit"), style.duration("fade"))

    function replay() {
        // A live page doesn't teleport to its starting pose. A change in
        // active reverses the real controller, preserving its derivatives.
        if (presentationActive && active && !running) transition.replay();
    }
    function settle() { transition.settle(); }

    property Shell.MotionStyle style: Shell.MotionStyle {
        theme: motion.policy
        channel: "sheet"
    }
    property Shell.MotionTransition transition: Shell.MotionTransition {
        style: motion.style
        shown: motion.active
        presentationActive: motion.presentationActive
        animateOnCompleted: false
        measurePaintVelocity: true
    }
}
