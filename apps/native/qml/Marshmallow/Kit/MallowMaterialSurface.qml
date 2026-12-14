pragma ComponentBehavior: Bound
import QtQuick
import "../../../../../companion-shell/ThemeCatalog.js" as Catalog
import "../../../../../companion-shell/mallow-kit" as Kit
import "../../../../../companion-shell/motion.js" as Motion
import "../../../../../companion-shell/mallow-kit/MaterialFinishPolicy.js" as Policy

// Paint-only material. The original Rectangle owns hit targets, geometry and
// text backgrounds; no desktop capture or compositor service is required.
Rectangle {
    id: surface
    required property var theme
    property string material: "milk"
    property string surfaceRole: ""
    property bool decorative: true
    property bool preserveContentColor: false
    property real effectOpacity: 0
    property bool allowLocalBlur: false
    property var backdrop: null
    readonly property bool glass: material === "glass" || material === "translucent"
    readonly property bool opticalPresentationActive: visible
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
        && Number.isFinite(width) && width > 0 && Number.isFinite(height) && height > 0
    readonly property real opticalOpacity: strength(effectOpacity, 1)
    readonly property real gloss: strength(Catalog.opticalStrength(theme,surfaceRole,"glossStrength",0), 100)
    readonly property real texture: strength(Catalog.opticalStrength(theme,surfaceRole,"textureStrength",0), 100)
    readonly property real ornaments: strength(theme.decorationStrength, 100)
    readonly property real effects: strength(theme.effectStrength, 100)
    // Python's QVariantList is a QML sequence, not a JavaScript Array.
    readonly property var decorativeLayers: decorative ? Array.from(theme.effectLayers || []) : []
    function strength(value, maxValue) {
        return Number.isFinite(value) ? Math.max(0, Math.min(maxValue, value)) / maxValue : 0;
    }
    function finishContributes(material, decorative, gloss, texture, ornament, ornaments, layers, effects, width, height) {
        return Policy.contributes(Policy.channels(material,decorative ? ornament : "none",
            decorative ? layers : [],gloss,texture,ornaments,effects,width,height));
    }
    readonly property bool supported: theme.materialEffectsAllowed === true && !preserveContentColor
        && opticalOpacity > 0 && opticalPresentationActive
        && Motion.surfaceGpuBudget(width, height, Screen.devicePixelRatio, 1.04)
    readonly property bool gpuAllowed: supported && theme.gpuMaterialAllowed === true && glass
        && GraphicsInfo.api !== GraphicsInfo.Software && GraphicsInfo.api !== GraphicsInfo.Unknown
    readonly property bool gpuActive: optics.status === Loader.Ready
    readonly property bool localBlurActive: blur.status === Loader.Ready
    readonly property bool finishActive: finish.status === Loader.Ready
    property real inheritedRadius: theme.radius
    radius: Math.min(Catalog.roleRadius(theme,surfaceRole,inheritedRadius), width / 2, height / 2)
    color: theme.card

    // Opt-in acrylic edge (cards, floating panels): quiet outer hairline plus a
    // 1px top specular rim. Solid and firmer when transparency is reduced.
    property bool glassEdge: false
    readonly property color glassEdgeInk: theme.ink
    readonly property bool glassEdgeSolid: theme.reduceTransparency === true || theme.highContrast === true
    // A flat control needs no edge rectangles or resize bindings. Let the
    // loaded item provide the size so an inactive Loader can stay unsized.
    Loader {
        active: surface.glassEdge
        enabled: false
        sourceComponent: Item {
            width: surface.width
            height: surface.height
            Rectangle {
                objectName: "mallowSurfaceHairline"
                anchors.fill: parent
                radius: surface.radius
                color: "transparent"
                antialiasing: true
                Accessible.ignored: true
                visible: width > 2 && height > 2
                border.width: 1
                border.color: surface.theme.highContrast === true ? surface.theme.accent
                    : surface.theme.dark === true ? Qt.rgba(1, 1, 1, surface.glassEdgeSolid ? 0.18 : 0.10)
                    : Qt.rgba(surface.glassEdgeInk.r, surface.glassEdgeInk.g, surface.glassEdgeInk.b, surface.glassEdgeSolid ? 0.18 : 0.09)
            }
            Rectangle {
                objectName: "mallowSurfaceSpecularRim"
                anchors.top: parent.top
                anchors.topMargin: 1
                anchors.horizontalCenter: parent.horizontalCenter
                width: Math.max(0, parent.width - 2 * Math.max(2, surface.radius * 0.7))
                height: 1
                Accessible.ignored: true
                visible: !surface.glassEdgeSolid && width > 4
                color: surface.theme.dark === true ? Qt.rgba(1, 1, 1, 0.12) : Qt.rgba(1, 1, 1, 0.65)
            }
        }
    }

    // A single local, app-owned background is eligible for sampling. It is
    // explicitly marked by MallowWindow, never the application content tree.
    Loader {
        id: blur
        anchors.fill: parent
        active: surface.gpuAllowed && surface.allowLocalBlur && !!surface.backdrop
            && surface.backdrop !== surface && surface.backdrop.mallowBackdrop === true
            && Motion.surfaceGpuBudget(surface.backdrop.width, surface.backdrop.height, Screen.devicePixelRatio, 1)
        enabled: false
        opacity: surface.opticalOpacity / 3
        sourceComponent: MallowLocalBlur {
            backdrop: surface.backdrop
            corner: surface.radius
        }
    }
    Loader {
        id: finish
        active: surface.supported && surface.finishContributes(surface.material, surface.decorative,
            surface.gloss, surface.texture, surface.theme.decoration, surface.ornaments,
            surface.decorativeLayers, surface.effects, surface.width, surface.height)
        enabled: false
        opacity: surface.opticalOpacity / 3
        // Leave this Loader unsized: the Canvas owns its cached raster size
        // and scales it once to the current surface during a throttled resize.
        sourceComponent: Kit.MaterialDecoration {
            targetWidth: surface.width
            targetHeight: surface.height
            theme: surface.theme
            surfaceColor: surface.color
            cornerRadius: surface.radius
            material: surface.material
            decoration: surface.decorative ? surface.theme.decoration : "none"
            effectLayers: surface.decorativeLayers
            effectStrength: surface.effects
            gloss: surface.gloss
            texture: surface.texture
            ornaments: surface.ornaments
            Accessible.ignored: true
        }
    }
    Loader {
        id: optics
        anchors.fill: parent
        active: surface.gpuAllowed && surface.gloss > 0
        enabled: false
        opacity: surface.opticalOpacity / 3
        sourceComponent: ShaderEffect {
            property vector2d resolution: Qt.vector2d(width,height)
            property real corner: surface.radius
            property real strength: surface.gloss
            property color highlight: "#ffffff"
            property color accent: surface.theme.accent
            fragmentShader: Qt.resolvedUrl("../../../../../companion-shell/shaders/surface-glass.frag.qsb")
            Accessible.ignored: true
        }
    }
}
