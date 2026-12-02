import QtQuick

// A normal Rectangle with a painted finish. Callers retain their own colour,
// radius, children and hit areas; the finish never creates an input surface.
Rectangle {
    id: surface
    required property var theme
    property string materialOverride: ""
    property string decorationOverride: ""
    property real glossOverride: -1
    property real textureOverride: -1
    property real decorationStrengthOverride: -1
    property bool decorative: true
    // Solid accent controls and semantic status colours retain their exact fill.
    property bool preserveContentColor: false
    readonly property string finish: materialOverride || (theme.material || "milk")
    readonly property string ornament: decorationOverride || (theme.decoration || "none")
    function setting(overrideValue, key, fallback) {
        const value = overrideValue >= 0 ? overrideValue : theme[key];
        return typeof value === "number" && isFinite(value) ? Math.max(0, Math.min(100, value)) : fallback;
    }
    radius: theme.surfaceRoundness !== undefined ? theme.surfaceRoundness : theme.radius
    color: theme.card
    antialiasing: radius > 0

    MaterialDecoration {
        anchors.fill: parent
        theme: surface.theme
        cornerRadius: surface.radius
        surfaceColor: surface.color
        material: surface.finish
        decoration: surface.decorative ? surface.ornament : "none"
        gloss: surface.setting(surface.glossOverride, "glossStrength", 60) / 100
        texture: surface.setting(surface.textureOverride, "textureStrength", 45) / 100
        ornaments: surface.setting(surface.decorationStrengthOverride, "decorationStrength", 55) / 100
        visible: !surface.preserveContentColor && surface.color.a > 0
                 && (["pudding", "glass", "jelly", "marshmallow", "porcelain", "paper"].includes(surface.finish)
                     || surface.decorative && surface.ornament !== "none")
    }
}
