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
    property real curve: theme.radius
    readonly property color foreground: selected && !pressed && !keyboardFocus ? theme.berry : theme.ink
    property color baseColor: filled ? theme.card : theme.paper

    readonly property bool animatePress: theme.motionEnabled && theme.motionStrength > 0
    property real pressure: animatePress && pressed ? 1 : 0
    readonly property real contentOffset: pressure * Math.min(3, theme.travel * theme.motionStrength / 8)
    radius: Math.max(0, Math.min(curve, width / 2, height / 2))
    antialiasing: true
    color: keyboardFocus || pressed ? theme.pressed : selected ? theme.tint : hovered ? theme.hover : baseColor
    transform: Translate { y: surface.contentOffset }
    Behavior on pressure {
        enabled: surface.animatePress
        NumberAnimation {
            duration: surface.theme.duration(surface.pressed ? Design.pressMs : Design.releaseMs)
            easing.type: surface.pressed ? Easing.OutCubic : Easing.OutBack
            easing.overshoot: Design.overshoot * surface.theme.motionStrength
        }
    }
    SurfaceShadow {
        dark: surface.theme.isDark
        cornerRadius: surface.radius
        depth: surface.animatePress ? 0.55 - 0.30 * surface.pressure : surface.pressed ? 0.25 : 0.55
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
