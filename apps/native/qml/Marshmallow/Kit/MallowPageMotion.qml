import QtQuick

// No layout or content objects. Consumers retain their real controls and
// apply these paint/geometry tracks to the visible page. Effects never spring.
QtObject {
    id: motion
    required property var theme
    property bool active: true
    property bool initialized: false
    property real xPhase: 1
    property real yPhase: 1
    property real scalePhase: 1
    property real fadePhase: 1
    readonly property bool spatial: theme.pageSpatial === true
    readonly property bool fade: theme.pageFade === true
    readonly property bool running: xClock.running || yClock.running || scaleClock.running || fadeClock.running
    readonly property real x: spatial ? theme.pageX * (1 - xPhase) : 0
    readonly property real y: spatial ? theme.pageY * (1 - yPhase) : 0
    readonly property real scale: spatial
        ? Math.max(0.7, Math.min(1.04, 1 + (theme.pageEntryScale - 1) * (1 - scalePhase))) : 1
    readonly property real opacity: fade
        ? theme.pageEntryOpacity + (1 - theme.pageEntryOpacity) * Math.max(0, Math.min(1, fadePhase)) : 1
    readonly property var quiet: [1/3, 1, 2/3, 1, 1, 1]

    function settle() {
        xClock.stop(); yClock.stop(); scaleClock.stop(); fadeClock.stop();
        xPhase = 1; yPhase = 1; scalePhase = 1; fadePhase = 1;
    }
    function replay() {
        if (!initialized || !active) return;
        // A second request during entry starts from its visible pose rather
        // than teleporting to the recipe's starting coordinates.
        if (running) return;
        settle();
        if (spatial && theme.pageEnterMs > 0) {
            xPhase = 0; yPhase = 0; scalePhase = 0;
            xClock.start(); yClock.start(); scaleClock.start();
        }
        if (fade && theme.pageFadeMs > 0) {
            fadePhase = 0; fadeClock.start();
        }
    }
    Component.onCompleted: { initialized = true; settle(); }
    onActiveChanged: if (initialized) { if (active) replay(); else settle(); }
    onThemeChanged: if (initialized) settle()

    property NumberAnimation xClock: NumberAnimation {
        target: motion; property: "xPhase"; to: 1
        duration: motion.theme.pageEnterMs || 0
        easing.bezierCurve: motion.theme.pageXCurve || motion.quiet
    }
    property NumberAnimation yClock: NumberAnimation {
        target: motion; property: "yPhase"; to: 1
        duration: motion.theme.pageEnterMs || 0
        easing.bezierCurve: motion.theme.pageYCurve || motion.quiet
    }
    property NumberAnimation scaleClock: NumberAnimation {
        target: motion; property: "scalePhase"; to: 1
        duration: motion.theme.pageEnterMs || 0
        easing.bezierCurve: motion.theme.pageScaleCurve || motion.quiet
    }
    property NumberAnimation fadeClock: NumberAnimation {
        target: motion; property: "fadePhase"; to: 1
        duration: motion.theme.pageFadeMs || 0
        easing.bezierCurve: motion.theme.pageFadeCurve || motion.quiet
    }
}
