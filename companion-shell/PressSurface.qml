import QtQuick
import "design.js" as Design

Rectangle {
    id: surface
    required property var theme
    property bool pressed: false
    property bool hovered: false
    property bool selected: false
    property bool keyboardFocus: false
    property bool filled: true
    // Only surfaces that float above the page cast a shadow. Controls inside a sheet stay flat.
    property bool raised: false
    property real curve: theme.radius
    readonly property color foreground: selected && !pressed && !keyboardFocus ? theme.berry : theme.ink
    property color baseColor: filled ? theme.card : theme.paper
    property bool snappingMotion: false
    readonly property color targetColor: keyboardFocus || pressed ? theme.pressed : selected ? theme.tint : hovered ? theme.hover : baseColor
    MotionStyle {
        id: motion
        theme: surface.theme
        channel: "controls"
        onSignatureChanged: {
            if (!pull) return;
            surface.snappingMotion = true;
            surface.pressure = Qt.binding(() => surface.targetPressure);
            surface.color = Qt.binding(() => surface.targetColor);
            surface.snappingMotion = false;
        }
    }

    readonly property bool animatePress: motion.spatial
    readonly property real targetPressure: animatePress && pressed ? 1 : 0
    property real pressure: targetPressure
    readonly property real effectivePressure: pull.suppressed ? 0 : pressure
    readonly property real pressDepth: animatePress ? effectivePressure * motion.pressDepth : 0
    readonly property real offsetScale: 6 / Math.max(6, Math.hypot(pull.offset.x, pressDepth + pull.offset.y))
    readonly property real contentOffsetX: pull.offset.x * offsetScale
    readonly property real contentOffset: (pressDepth + pull.offset.y) * offsetScale
    radius: Math.max(0, Math.min(curve, width / 2, height / 2))
    antialiasing: true
    color: targetColor
    // Only the painted surface deforms. Text and the control's input plane keep their shape.
    transform: [
        Translate { x: surface.contentOffsetX; y: surface.contentOffset },
        Scale {
            origin.x: surface.width / 2
            origin.y: surface.height / 2
            xScale: motion.spatial ? 1 + surface.effectivePressure * motion.stretch * 0.30 : 1
            yScale: motion.spatial ? 1 - surface.effectivePressure * motion.stretch : 1
        }
    ]
    // Press and hover change colour quickly on the way in and ease back out.
    Behavior on color {
        id: colorBehavior
        enabled: motion.enabled && !surface.snappingMotion
        ColorAnimation { id: colorAnimation; duration: motion.duration(Qt.colorEqual(colorBehavior.targetValue, surface.theme.pressed) ? "press" : "fade") }
    }
    PointerPull {
        id: pull
        objectName: "pressPointerPull"
        control: surface.parent
        theme: surface.theme
        pressed: surface.pressed
    }
    Behavior on pressure {
        id: pressureBehavior
        enabled: surface.animatePress && !surface.snappingMotion
        NumberAnimation {
            id: pressureAnimation
            duration: motion.duration(pressureBehavior.targetValue > 0 ? "press" : "release")
            easing.type: motion.easing(pressureBehavior.targetValue > 0 ? "press" : "release")
            easing.bezierCurve: motion.bezierCurve(pressureBehavior.targetValue > 0 ? "press" : "release")
            easing.overshoot: motion.overshoot
        }
    }
    Loader {
        anchors.fill: parent
        active: surface.raised
        z: -1
        sourceComponent: SurfaceShadow {
            dark: surface.theme.isDark === true
            cornerRadius: surface.radius
            depth: surface.animatePress ? 0.55 - 0.30 * surface.effectivePressure : surface.pressed ? 0.25 : 0.55
        }
    }
    Rectangle {
        visible: surface.keyboardFocus
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 7
        width: 7
        height: 7
        radius: width / 2
        color: surface.theme.berry
    }
}
