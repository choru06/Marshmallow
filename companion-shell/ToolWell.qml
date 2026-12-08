// SPDX-License-Identifier: MIT
import QtQuick
import "design.js" as Design

// The tool family shares a quiet sugar edge and an immediate semantic
// focus outline. Neither paint layer moves or changes the input rectangle.
Rectangle {
    id: well
    required property var theme
    property bool focused: false
    property bool available: true
    property bool pressed: false
    property bool recessed: false
    readonly property real gloss: strength(theme.glossStrength, 60)
    readonly property real texture: strength(theme.textureStrength, 45)
    function strength(value, fallback) {
        return (typeof value === "number" && Number.isFinite(value)
            ? Math.max(0, Math.min(100, value)) : fallback) / 100;
    }
    readonly property bool finishAllowed: available && !focused && !pressed
        && theme.highContrast !== true && theme.reduceTransparency !== true
        && (theme.effectiveGraphicsQuality || theme.graphicsQuality) !== "simple"
        && (gloss > 0 || texture > 0)
    radius: Math.max(0, Math.min(theme.radius ?? Design.radius, width / 2, height / 2))
    color: pressed ? theme.pressed : theme.card
    border.width: focused || theme.highContrast === true ? 2 : 1
    border.color: focused || theme.highContrast === true ? theme.berry : theme.stroke
    Rectangle {
        id: lip
        objectName: "toolWellLip"
        anchors.fill: parent
        anchors.margins: 2
        radius: Math.max(0, well.radius - 2)
        visible: well.finishAllowed && width >= 8 && height >= 8
        enabled: false
        Accessible.ignored: true
        readonly property real edge: Math.min(0.12, 4 / Math.max(1, height))
        readonly property color light: Qt.rgba(1, 1, 1, 0.18 * well.gloss)
        readonly property color shade: Qt.rgba(0, 0, 0, 0.12 * well.texture)
        gradient: Gradient {
            GradientStop { position: 0; color: well.recessed ? lip.shade : lip.light }
            GradientStop { position: lip.edge; color: "transparent" }
            GradientStop { position: 1 - lip.edge; color: "transparent" }
            GradientStop { position: 1; color: well.recessed ? lip.light : lip.shade }
        }
    }
}
