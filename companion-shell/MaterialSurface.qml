import QtQuick
import Quickshell
import "motion.js" as Motion
import "MaterialFinishPolicy.js" as FinishPolicy

// A normal Rectangle with a painted finish. Callers retain their own colour,
// radius, children and hit areas; the finish never creates an input surface.
Rectangle {
    id: surface
    required property var theme
    property string surfaceRole: ""
    property string materialOverride: ""
    property string decorationOverride: ""
    property var effectLayersOverride: null
    property real effectStrengthOverride: -1
    property real glossOverride: -1
    property real textureOverride: -1
    property real decorationStrengthOverride: -1
    property bool decorative: true
    // Structural transitions stretch the existing cached finish, not its Canvas.
    property bool holdFinishRaster: false
    // Opt-in diagnostics may observe the actual Canvas without traversing children.
    readonly property alias finishRaster: finishCanvas
    // Explicit opt-in only for actual dock and sheet surfaces. Never capture
    // the compositor or change the rectangle, content, or input bounds.
    property real glassStrength: 0
    property bool nativeBackdropBlur: false
    readonly property string finishQuality: theme.effectiveGraphicsQuality || theme.graphicsQuality || "balanced"
    readonly property bool gpuGlassSurface: glassStrength>0 && visible
        && FinishPolicy.glass(finishQuality, theme.highContrast, theme.reduceTransparency, preserveContentColor, color.a)
        && Motion.surfaceGlassAllowed(width,height,Screen.devicePixelRatio,glassStrength,nativeBackdropBlur,1.04)
        && Quickshell.env("MARSHMALLOW_SURFACE_GLASS_SHADER")==="1"
        && GraphicsInfo.api!==GraphicsInfo.Software && GraphicsInfo.api!==GraphicsInfo.Unknown
    // Solid accent controls and semantic status colours retain their exact fill.
    property bool preserveContentColor: false
    readonly property string finish: {
        if (materialOverride) return materialOverride;
        const materials = theme.surfaceMaterials;
        const roleMaterial = materials && surfaceRole ? materials[surfaceRole] : "";
        return typeof roleMaterial === "string" && roleMaterial && roleMaterial !== "inherit"
            ? roleMaterial : (theme.material || "milk");
    }
    readonly property string ornament: decorationOverride || (theme.decoration || "none")
    readonly property var activeEffects: {
        const layers = effectLayersOverride !== null ? effectLayersOverride : theme.effectLayers;
        // Qt model roles can expose a sequence instead of a JavaScript Array.
        if (!layers || typeof layers !== "object" || typeof layers.length !== "number") return [];
        const allowed = ["prism", "aurora", "sugar", "bubbles", "stitches", "foil"];
        const active = [];
        for (let index = 0; index < Math.min(layers.length, 64) && active.length < 2; ++index) {
            const value = layers[index];
            if (allowed.includes(value) && !active.includes(value)) active.push(value);
        }
        return active;
    }
    function setting(overrideValue, key, fallback) {
        const value = overrideValue >= 0 ? overrideValue : theme[key];
        return typeof value === "number" && isFinite(value) ? Math.max(0, Math.min(100, value)) : fallback;
    }
    radius: theme.surfaceRoundness !== undefined ? theme.surfaceRoundness : theme.radius
    color: theme.card
    antialiasing: radius > 0

    Loader {
        objectName: "surfaceGlassShader"
        anchors.fill: parent
        enabled: false
        active: surface.gpuGlassSurface
        sourceComponent: ShaderEffect {
            property vector2d resolution: Qt.vector2d(width,height)
            property real corner: surface.radius
            property real strength: surface.glassStrength
            property color highlight: "#ffffff"
            property color accent: surface.theme.berry
            fragmentShader: Qt.resolvedUrl("shaders/surface-glass.frag.qsb")
            Accessible.ignored: true
        }
    }

    MaterialDecoration {
        id: finishCanvas
        objectName: "materialFinish"
        theme: surface.theme
        cornerRadius: surface.radius
        holdRaster: surface.holdFinishRaster
        surfaceColor: surface.color
        material: surface.finish
        decoration: surface.decorative ? surface.ornament : "none"
        effectLayers: surface.activeEffects
        effectStrength: surface.setting(surface.effectStrengthOverride, "effectStrength", 55) / 100
        gloss: surface.setting(surface.glossOverride, "glossStrength", 60) / 100
        texture: surface.setting(surface.textureOverride, "textureStrength", 45) / 100
        // Fallbacks are Config's defaults (SettingsSchema).
        ornaments: surface.setting(surface.decorationStrengthOverride, "decorationStrength", 40) / 100
        visible: FinishPolicy.raster(surface.finishQuality, surface.theme.highContrast, surface.preserveContentColor,
            surface.color.a, material, gloss, texture, decoration, ornaments, effectLayers.length, effectStrength,
            surface.width, surface.height)
    }
}
