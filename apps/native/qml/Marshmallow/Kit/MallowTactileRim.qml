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
    readonly property real gloss: motion.gloss
    readonly property real texture: motion.texture
    readonly property var contactPose: motion.rimPose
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
        GradientStop { position: 0; color: rim.edgeTone(0.4 * rim.contactPose.topLight, 0.47 * rim.contactPose.topShade) }
        GradientStop { position: rim.edge; color: "transparent" }
        GradientStop { position: 1 - rim.edge; color: "transparent" }
        GradientStop { position: 1; color: rim.edgeTone(0.43 * rim.contactPose.bottomLight, 0.6 * rim.contactPose.bottomShade) }
    }
    // One narrow cross-axis gradient, invisible at rest or for a centred
    // keyboard press. It shares the shell's contact weights and the original
    // native pressure clock; the central text and semantic fill stay exact.
    Rectangle {
        id: sideRim
        objectName: "mallowSideContactRim"
        anchors.fill: parent
        radius: rim.radius
        enabled: false
        Accessible.ignored: true
        visible: rim.visible && Math.max(rim.contactPose.leftLight,
            rim.contactPose.leftShade, rim.contactPose.rightLight, rim.contactPose.rightShade) > 0.002
        readonly property real edge: Math.min(0.12, 4 / Math.max(1, width))
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: rim.edgeTone(0.5 * rim.contactPose.leftLight, 0.5 * rim.contactPose.leftShade) }
            GradientStop { position: sideRim.edge; color: "transparent" }
            GradientStop { position: 1 - sideRim.edge; color: "transparent" }
            GradientStop { position: 1; color: rim.edgeTone(0.5 * rim.contactPose.rightLight, 0.5 * rim.contactPose.rightShade) }
        }
    }
}
