import QtQuick
import Quickshell
import "motion.js" as Motion
import "mallow-kit/MaterialFinishPolicy.js" as FinishPolicy
import "mallow-kit" as Kit
import "ThemeCatalog.js" as Catalog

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
    // Null until first visible use; diagnostics must guard this optional Canvas.
    readonly property var finishRaster: finishLoader.item
    readonly property bool paintPresented: FinishPolicy.presented(visible, !!Window.window
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized)
    readonly property bool finishPresentationActive: paintPresented
        && Number.isFinite(width) && width > 0 && Number.isFinite(height) && height > 0
    readonly property bool finishRequested: finishPresentationActive
        && FinishPolicy.raster(finishQuality, theme.highContrast, preserveContentColor,
            color.a, finish, decorative ? ornament : "none", activeEffects.length)
    // The structural recipe keeps an existing raster alive. A new raster
    // needs an actual visible contribution, not merely a selected material.
    readonly property real effectiveGloss: setting(glossOverride,"glossStrength",60) / 100
    readonly property real effectiveTexture: setting(textureOverride,"textureStrength",45) / 100
    readonly property real effectiveOrnaments: setting(decorationStrengthOverride,"decorationStrength",40) / 100
    readonly property real effectiveEffects: setting(effectStrengthOverride,"effectStrength",55) / 100
    readonly property bool firstFinishRequested: finishRequested && FinishPolicy.contributes(FinishPolicy.channels(
        finish, decorative ? ornament : "none", activeEffects, effectiveGloss, effectiveTexture,
        effectiveOrnaments,effectiveEffects,width,height))
    // Explicit opt-in only for actual dock and sheet surfaces. Never capture
    // the compositor or change the rectangle, content, or input bounds.
    property real glassStrength: 0
    property bool nativeBackdropBlur: false
    readonly property string finishQuality: theme.effectiveGraphicsQuality || theme.graphicsQuality || "balanced"
    readonly property bool gpuGlassSurface: glassStrength>0 && finishPresentationActive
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
        const value = overrideValue >= 0 ? overrideValue : Catalog.opticalStrength(theme,surfaceRole,key,fallback);
        return typeof value === "number" && isFinite(value) ? Math.max(0, Math.min(100, value)) : fallback;
    }
    radius: Catalog.roleRadius(theme,surfaceRole,theme.surfaceRoundness !== undefined ? theme.surfaceRoundness : theme.radius)
    color: theme.card
    antialiasing: radius > 0

    // Opt-in acrylic edge for floating panels and cards: a quiet outer hairline
    // and a 1px top specular rim. Both are paint-only children. Reduced
    // transparency gets a firmer solid hairline; high contrast a real outline.
    property bool glassEdge: false
    readonly property bool glassEdgeSolid: theme.reduceTransparency === true || theme.highContrast === true
    // Flat controls never need the panel edge or its geometry bindings.
    Loader {
        anchors.fill: parent
        active: surface.glassEdge
        enabled: false
        sourceComponent: Rectangle {
            objectName: "surfaceHairline"
            radius: surface.radius
            color: "transparent"
            antialiasing: true
            Accessible.ignored: true
            visible: width > 2 && height > 2
            border.width: surface.theme.highContrast === true ? 2 : 1
            border.color: surface.theme.highContrast === true ? (surface.theme.stroke || surface.theme.berry)
                : surface.theme.isDark ? Qt.rgba(1, 1, 1, surface.glassEdgeSolid ? 0.18 : 0.10)
                : Qt.rgba(surface.theme.ink.r, surface.theme.ink.g, surface.theme.ink.b, surface.glassEdgeSolid ? 0.18 : 0.09)
            Rectangle {
                objectName: "surfaceSpecularRim"
                anchors.top: parent.top
                anchors.topMargin: 1
                anchors.horizontalCenter: parent.horizontalCenter
                width: Math.max(0, parent.width - 2 * Math.max(2, surface.radius * 0.7))
                height: 1
                Accessible.ignored: true
                visible: !surface.glassEdgeSolid && width > 4
                color: surface.theme.isDark ? Qt.rgba(1, 1, 1, 0.12) : Qt.rgba(1, 1, 1, 0.65)
            }
        }
    }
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

    // A live theme edit can invalidate activeEffects while finishRequested
    // is being evaluated. Synchronously creating a child from its change
    // handler makes that child's palette/effect bindings read back into the
    // same update stack. First use is an owned, cancellable next-turn action.
    function queueFirstFinish() {
        if (!finishLoader || !firstFinishTurn) return;
        if (finishLoader.active || !firstFinishRequested) {
            firstFinishTurn.stop();
            return;
        }
        if (!firstFinishTurn.running) firstFinishTurn.start();
    }
    function createFirstFinish() {
        if (firstFinishRequested && !finishLoader.active) finishLoader.active = true;
    }
    Timer {
        id: firstFinishTurn
        interval: 0
        onTriggered: surface.createFirstFinish()
    }
    Loader {
        id: finishLoader
        objectName: "materialFinishLoader"
        active: false
        visible: surface.finishRequested
        // Keep the first raster across hover, visibility and policy changes.
        readonly property bool requested: surface.firstFinishRequested
        onRequestedChanged: surface.queueFirstFinish()
        Component.onCompleted: surface.queueFirstFinish()
        // No Loader size: the raster owns its throttled/held geometry.
        sourceComponent: Kit.MaterialDecoration {
            objectName: "materialFinish"
            targetWidth: surface.width
            targetHeight: surface.height
            theme: surface.theme
            cornerRadius: surface.radius
            holdRaster: surface.holdFinishRaster
            surfaceColor: surface.color
            material: surface.finish
            decoration: surface.decorative ? surface.ornament : "none"
            effectLayers: surface.activeEffects
            effectStrength: surface.effectiveEffects
            gloss: surface.effectiveGloss
            texture: surface.effectiveTexture
            // Fallbacks are Config's defaults (SettingsSchema).
            ornaments: surface.effectiveOrnaments
        }
    }
}
