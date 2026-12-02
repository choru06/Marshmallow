import QtQuick
import "design.js" as Design

Rectangle {
    id: surface
    required property var theme
    property bool pressed: false
    property bool hovered: false
    property bool selected: false
    property bool strong: false
    property bool keyboardFocus: false
    property bool filled: true
    // Only surfaces that float above the page cast a shadow. Controls inside a sheet stay flat.
    property bool raised: false
    property real curve: theme.radius
    readonly property color foreground: strong ? theme.paper : selected && !pressed && !keyboardFocus ? theme.berry : theme.ink
    property color baseColor: filled ? theme.card : theme.paper

    readonly property bool animatePress: theme.motionEnabled && theme.motionStrength > 0
    property real pressure: animatePress && pressed ? 1 : 0
    readonly property real effectivePressure: pull.suppressed ? 0 : pressure
    readonly property real pressDepth: animatePress ? effectivePressure * Math.min(3, theme.travel * theme.motionStrength / 8) : 0
    readonly property real offsetScale: 4 / Math.max(4, Math.hypot(pull.offset.x, pressDepth + pull.offset.y))
    readonly property real contentOffsetX: pull.offset.x * offsetScale
    readonly property real contentOffset: (pressDepth + pull.offset.y) * offsetScale
    radius: Math.max(0, Math.min(curve, width / 2, height / 2))
    antialiasing: true
    // Keep emphasized actions on an accent surface in every state. A pale hover
    // surface would make their pale label and icon disappear.
    color: strong ? Qt.tint(theme.berry, Qt.rgba(theme.ink.r, theme.ink.g, theme.ink.b, pressed ? 0.16 : hovered ? 0.08 : 0))
         : keyboardFocus || pressed ? theme.pressed : selected ? theme.tint : hovered ? theme.hover : baseColor
    transform: Translate { x: surface.contentOffsetX; y: surface.contentOffset }
    // Press and hover change colour quickly on the way in and ease back out.
    Behavior on color {
        enabled: surface.theme.motionEnabled
        ColorAnimation { duration: surface.theme.duration(surface.pressed ? 60 : 160) }
    }
    PointerPull {
        id: pull
        control: surface.parent
        theme: surface.theme
        pressed: surface.pressed
    }
    Behavior on pressure {
        enabled: surface.animatePress
        NumberAnimation {
            duration: surface.theme.duration(surface.pressed ? Design.pressMs : Design.releaseMs)
            easing.type: surface.pressed ? Easing.OutCubic : Easing.OutBack
            easing.overshoot: Design.overshoot * surface.theme.motionStrength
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
        anchors.fill: parent
        anchors.margins: 3
        radius: Math.max(0, surface.radius - 3)
        color: "transparent"
        border.width: 2
        border.color: surface.strong ? surface.theme.paper : surface.theme.berry
    }
}
