import QtQuick

// Native counterpart of PressSurface's tactile lip: one cheap scene-graph
// rectangle, no texture capture, Canvas, shader, input handler or own clock.
Rectangle {
    id: rim
    objectName: "mallowTactileRim"
    required property var theme
    required property var motion
    required property real corner
    anchors.fill: parent
    anchors.margins: 1
    radius: Math.max(0, corner - 1)
    enabled: false
    Accessible.ignored: true
    readonly property real gloss: Math.max(0, Math.min(100, theme.glossStrength || 0)) / 100
    readonly property real texture: Math.max(0, Math.min(100, theme.textureStrength || 0)) / 100
    visible: width >= 8 && height >= 8 && motion.rimAllowed
        && (gloss > 0 || texture > 0)
        && (motion.rimPress > 0.005 || motion.rimLift > 0.005)
    // A narrow edge: the central label background and focus outline remain
    // unchanged. Hover/rebound catches top light, pressure inverts the lip.
    readonly property real edge: Math.min(0.12, 4 / Math.max(1, height))
    function edgeTone(light, shade) {
        const sum = light + shade;
        if (sum <= 0) return "transparent";
        const gray = light / sum;
        return Qt.rgba(gray, gray, gray, Math.min(0.20, sum));
    }
    gradient: Gradient {
        GradientStop { position: 0; color: rim.edgeTone(0.18 * rim.gloss * rim.motion.rimLift, 0.15 * rim.texture * rim.motion.rimPress) }
        GradientStop { position: rim.edge; color: "transparent" }
        GradientStop { position: 1 - rim.edge; color: "transparent" }
        GradientStop { position: 1; color: rim.edgeTone(0.18 * rim.gloss * rim.motion.rimPress, 0.12 * rim.texture * rim.motion.rimLift) }
    }
}
