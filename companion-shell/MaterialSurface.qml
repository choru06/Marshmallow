import QtQuick
import Quickshell
import "motion.js" as Motion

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
    readonly property var finishRaster: finishLoader.item
    readonly property bool finishRequested: visible
        && (theme.effectiveGraphicsQuality || theme.graphicsQuality) !== "simple"
        && !preserveContentColor && color.a > 0
        && (["pudding", "glass", "jelly", "marshmallow", "porcelain", "paper", "honey", "sorbet", "knit", "sticker", "pearl"].includes(finish)
            || decorative && ornament !== "none" || activeEffects.length > 0)
    // Explicit opt-in only for actual dock and sheet surfaces. Never capture
    // the compositor or change the rectangle, content, or input bounds.
    property real glassStrength: 0
    property bool nativeBackdropBlur: false
    readonly property bool gpuGlassSurface: glassStrength>0 && visible && color.a>0 && color.a<1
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

    Loader {
        id: finishLoader
        objectName: "materialFinishLoader"
        active: false
        visible: surface.finishRequested
        // Latch at first visible use; do not recreate on press/hover or
        // quality switches. No Canvas or paint timers for never-used finishes.
        readonly property bool requested: surface.finishRequested
        onRequestedChanged: if (requested) active = true
        Component.onCompleted: if (requested) active = true
        // No explicit Loader size: the raster keeps its independent size
        // during throttled resizes and morphs.
        sourceComponent: MaterialDecoration {
            targetWidth: surface.width
            targetHeight: surface.height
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
        }
    }
}
