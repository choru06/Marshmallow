import QtQuick
import "../../../../../companion-shell" as Shell
import "../../../../../companion-shell/motion.js" as Motion

// Paint-only material. The original Rectangle owns hit targets, geometry and
// text backgrounds; no desktop capture or compositor service is required.
Rectangle {
    id: surface
    required property var theme
    property string material: "milk"
    property bool decorative: true
    property bool preserveContentColor: false
    property real effectOpacity: 0
    property bool allowLocalBlur: false
    property var backdrop: null
    readonly property bool glass: material === "glass" || material === "translucent"
    readonly property bool supported: theme.materialEffectsAllowed === true && !preserveContentColor
        && effectOpacity > 0 && visible && Motion.surfaceGpuBudget(width, height, Screen.devicePixelRatio, 1.04)
    readonly property bool gpuAllowed: supported && theme.gpuMaterialAllowed === true && glass
        && GraphicsInfo.api !== GraphicsInfo.Software && GraphicsInfo.api !== GraphicsInfo.Unknown
    readonly property bool gpuActive: optics.status === Loader.Ready
    readonly property bool localBlurActive: blur.status === Loader.Ready
    readonly property bool finishActive: finish.status === Loader.Ready
    radius: Math.min(theme.radius, width / 2, height / 2)
    color: theme.card

    // A single local, app-owned background is eligible for sampling. It is
    // explicitly marked by MallowWindow, never the application content tree.
    Loader {
        id: blur
        anchors.fill: parent
        active: surface.gpuAllowed && surface.allowLocalBlur && !!surface.backdrop
            && surface.backdrop !== surface && surface.backdrop.mallowBackdrop === true
            && Motion.surfaceGpuBudget(surface.backdrop.width, surface.backdrop.height, Screen.devicePixelRatio, 1)
        enabled: false
        opacity: surface.effectOpacity / 3
        sourceComponent: MallowLocalBlur {
            backdrop: surface.backdrop
            corner: surface.radius
        }
    }
    Loader {
        id: finish
        anchors.fill: parent
        active: surface.supported && (["pudding","glass","jelly","marshmallow","porcelain","paper","honey",
            "sorbet","knit","sticker","pearl"].includes(surface.material)
            || surface.decorative && (surface.theme.decoration !== "none" || surface.theme.effectLayers.length > 0))
        enabled: false
        opacity: surface.effectOpacity / 3
        sourceComponent: Shell.MaterialDecoration {
            theme: surface.theme
            surfaceColor: surface.color
            cornerRadius: surface.radius
            material: surface.material
            decoration: surface.decorative ? surface.theme.decoration : "none"
            effectLayers: surface.decorative ? surface.theme.effectLayers : []
            effectStrength: surface.theme.effectStrength / 100
            gloss: surface.theme.glossStrength / 100
            texture: surface.theme.textureStrength / 100
            ornaments: surface.theme.decorationStrength / 100
            Accessible.ignored: true
        }
    }
    Loader {
        id: optics
        anchors.fill: parent
        active: surface.gpuAllowed
        enabled: false
        opacity: surface.effectOpacity / 3
        sourceComponent: ShaderEffect {
            property vector2d resolution: Qt.vector2d(width,height)
            property real corner: surface.radius
            property real strength: surface.theme.glossStrength / 100
            property color highlight: "#ffffff"
            property color accent: surface.theme.accent
            fragmentShader: Qt.resolvedUrl("../../../../../companion-shell/shaders/surface-glass.frag.qsb")
            Accessible.ignored: true
        }
    }
}
