pragma ComponentBehavior: Bound
import QtQuick
import "ThemeCatalog.js" as ThemeCatalog
import "PreviewPolicy.js" as Policy

// A small, real material composition. It uses the same renderer as shell surfaces.
Item {
    id: preview
    required property var theme
    required property var values
    property bool compact: false
    // Gallery cards stay static. Only the live, explicitly opened press
    // specimen opts into the actual motion resolver.
    property bool motionSpecimen: false
    property string specimenDessert: ""
    // The normal gallery retains its designed backdrop. Audit modes explicitly
    // select either the opaque fallback or a deterministic black/white stage.
    property string backdropSample: "styled"
    readonly property bool simulatedBackdrop: backdropSample === "black" || backdropSample === "white"
    readonly property color backdropColor: backdropSample === "black" ? "#000000"
        : backdropSample === "white" ? "#FFFFFF" : sample.wallpaper
    readonly property bool requestedDark: values.appearanceMode === "dark" ? true
                                : values.appearanceMode === "light" ? false : theme.isDark
    // Match Config's light fallback when the dark palette is unavailable.
    readonly property bool dark: requestedDark && !!theme.darkPalettes
    readonly property var basePalette: {
        const palettes = dark && theme.darkPalettes ? theme.darkPalettes : theme.lightPalettes;
        return palettes[values.flavour] || palettes.Strawberry;
    }
    readonly property var previewOptions: Policy.options(values, theme.highContrast, theme.reduceTransparency)
    readonly property var samplePalette: ThemeCatalog.resolvePalette(basePalette, previewOptions, dark)
    function colorForMaterial(material, allowAlpha) {
        const body = ThemeCatalog.rgb(ThemeCatalog.surfaceTone(samplePalette, material));
        // A normal gallery specimen has its own smooth backdrop.
        const alpha = ThemeCatalog.surfaceAlpha(material, previewOptions,
            allowAlpha === undefined ? !previewOptions.highContrast : allowAlpha);
        return Qt.rgba(body[0] / 255, body[1] / 255, body[2] / 255, alpha);
    }
    function materialForRole(role) { return ThemeCatalog.effectiveMaterial(previewOptions, role); }
    readonly property alias sampleTheme: sample
    // Semantic colors and their specimen update atomically. The live
    // press specimen still owns its own interaction animation.
    implicitWidth: 264
    implicitHeight: compact ? 116 : 172
    clip: true
    Accessible.ignored: true

    QtObject {
        id: sample
        readonly property bool isDark: preview.dark
        readonly property color paper: preview.samplePalette.paper
        readonly property color card: preview.samplePalette.card
        readonly property color tint: preview.samplePalette.tint
        readonly property string colorMode: Policy.mode(preview.previewOptions)
        readonly property bool customColorsEnabled: preview.values.customColorsEnabled === true
        readonly property bool glassInk: Policy.glassInk(preview.previewOptions)
        readonly property color berry: preview.samplePalette.berry
        readonly property color ink: preview.samplePalette.ink
        readonly property color secondary: preview.samplePalette.secondary
        readonly property color wallpaper: preview.samplePalette.wallpaper
        readonly property color stroke: highContrast ? berry : Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.24))
        readonly property color hover: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.08))
        readonly property color pressed: preview.samplePalette.pressed
        readonly property color pressedStrong: preview.samplePalette.pressedStrong
        readonly property color pressRippleColor: preview.samplePalette.pressRippleColor
        readonly property string graphicsQuality: preview.theme.onBatteryPower === true
            && (preview.values.graphicsOnBattery === undefined ? preview.theme.graphicsOnBattery === true : preview.values.graphicsOnBattery === true)
            ? "simple" : (preview.values.graphicsQuality || preview.theme.graphicsQuality || "balanced")
        readonly property string material: preview.values.material || "milk"
        readonly property string decoration: preview.values.decoration || "none"
        readonly property var surfaceMaterials: preview.values.surfaceMaterials || {}
        readonly property var surfaceOptics: preview.values.surfaceOptics || ({})
        readonly property var surfaceRadii: preview.values.surfaceRadii || ({})
        readonly property var effectLayers: preview.values.effectLayers || []
        readonly property int effectStrength: preview.values.effectStrength === undefined ? 55 : preview.values.effectStrength
        readonly property string pressResponse: preview.values.pressResponse || "classic"
        readonly property int surfaceRoundness: preview.values.surfaceRoundness === undefined ? 24 : preview.values.surfaceRoundness
        readonly property int radius: surfaceRoundness
        readonly property int glossStrength: preview.values.glossStrength === undefined ? 60 : preview.values.glossStrength
        readonly property int textureStrength: preview.values.textureStrength === undefined ? 45 : preview.values.textureStrength
        readonly property int decorationStrength: preview.values.decorationStrength === undefined ? 40 : preview.values.decorationStrength
        readonly property int shadowStrength: preview.values.shadowStrength === undefined ? 55 : preview.values.shadowStrength
        readonly property int opacityPercent: preview.values.opacityPercent || 90
        readonly property bool animationsEnabled: preview.motionSpecimen
            && preview.theme.animationsEnabled !== false && preview.values.animationsEnabled !== false
        readonly property bool motionEnabled: animationsEnabled
        readonly property bool reducedMotion: !preview.motionSpecimen
            || preview.theme.reducedMotion === true || preview.values.reducedMotion === true
        readonly property bool fades: preview.theme.fades !== false && preview.values.fades !== false
        readonly property real speed: preview.values.speed || 1
        readonly property real motionStrength: preview.motionSpecimen ? (preview.values.motionStrength ?? 1) : 0
        readonly property real motionDistance: preview.motionSpecimen ? (preview.values.motionDistance ?? 12) : 0
        readonly property real travel: motionEnabled && !reducedMotion ? motionDistance : 0
        readonly property string motionBase: preview.values.motionBase || "house"
        readonly property string motionDessert: preview.specimenDessert || preview.values.motionDessert || "marshmallow"
        readonly property var motionOverrides: Object.assign({}, preview.values.motionOverrides || {}, {ambientEnabled: false})
        readonly property bool highContrast: preview.previewOptions.highContrast
        readonly property bool reduceTransparency: preview.previewOptions.reduceTransparency
        readonly property var typeScale: preview.theme.typeScale
        readonly property string fontFamily: preview.theme.fontFamily
        function duration(ms) { return motionEnabled ? Math.round(Math.max(0, ms) / Math.max(0.5, speed)) : 0; }
        function fontAxes(weight) { return preview.theme.fontAxes(weight); }
        function materialForRole(role) { return preview.materialForRole(role); }
        // Audit samples mirror the shell's panel/dock backdrop policy; the
        // normal styled specimen keeps the gallery's controlled gradient.
        function surfaceColor(blurAvailable, role) {
            const selected = preview.materialForRole(role);
            if (preview.backdropSample === "styled") return preview.colorForMaterial(selected);
            const fallback = preview.colorForMaterial(selected, false);
            if (!preview.simulatedBackdrop || blurAvailable !== true
                || (role !== "panel" && role !== "dock")) return fallback;
            return Qt.rgba(fallback.r, fallback.g, fallback.b,
                ThemeCatalog.backdropOpacity(preview.previewOptions, selected));
        }
    }

    // Keep the sample values available to editors and accessibility while
    // allocating the four real material surfaces only for painted cards.
    property bool renderSpecimen: true
    property real backdropRadius: compact ? 10 : 14
    Loader {
        anchors.fill: parent
        active: preview.renderSpecimen
        sourceComponent: Item {
            Rectangle {
                anchors.fill: parent
                radius: preview.backdropRadius
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: preview.backdropColor }
                    GradientStop { position: 0.46; color: preview.simulatedBackdrop ? preview.backdropColor : Qt.tint(sample.wallpaper, Qt.rgba(sample.tint.r, sample.tint.g, sample.tint.b, 0.65)) }
                    GradientStop { position: 1; color: preview.simulatedBackdrop ? preview.backdropColor : Qt.tint(sample.wallpaper, Qt.rgba(sample.berry.r, sample.berry.g, sample.berry.b, 0.22)) }
                }
                Accessible.ignored: true
            }
            MaterialSurface {
                id: specimen
                objectName: "previewPanel"
                x: preview.compact ? 8 : 12
                y: preview.compact ? 10 : 16
                width: parent.width - 2 * x
                height: preview.compact ? 76 : Math.min(108, preview.height - 64)
                theme: sample
                surfaceRole: "panel"
                radius: Math.min(width / 2, height / 2, ThemeCatalog.roleRadius(sample,"panel",Math.min(sample.surfaceRoundness, preview.compact ? 10 : 14)))
                color: sample.surfaceColor(preview.simulatedBackdrop, "panel")
                SurfaceShadow {
                    objectName: "previewSurfaceShadow"
                    theme: sample
                    dark: sample.isDark
                    cornerRadius: specimen.radius
                }
                Text {
                    x: preview.compact ? 12 : 16
                    y: preview.compact ? 11 : 15
                    width: parent.width - (preview.compact ? 61 : 91)
                    text: "09:41"
                    color: sample.ink
                    font.family: preview.theme.fontFamily
                    font.variableAxes: preview.theme.fontAxes(Font.DemiBold)
                    font.weight: Font.DemiBold
                    font.pixelSize: preview.compact ? 17 : 24
                    elide: Text.ElideRight
                }
                MaterialSurface {
                    id: controlSpecimen
                    objectName: "previewControl"
                    x: preview.compact ? 12 : 16
                    y: preview.compact ? 42 : specimen.height - 32
                    width: Math.min(preview.compact ? 56 : 72, parent.width * 0.43)
                    height: preview.compact ? 23 : 24
                    theme: sample
                    surfaceRole: "control"
                    decorative: false
                    radius: Math.min(width / 2, height / 2, ThemeCatalog.roleRadius(sample,"control",Math.min(sample.surfaceRoundness, 8)))
                    color: sample.surfaceColor(false, "control")
                    border.width: 1
                    border.color: sample.stroke
                    Text {
                        anchors.centerIn: parent
                        text: qsTr("소리")
                        color: sample.ink
                        font.family: preview.theme.fontFamily
                        font.pixelSize: preview.compact ? 11 : 13
                    }
                }
                Rectangle {
                    anchors.right: parent.right
                    anchors.rightMargin: preview.compact ? 12 : 16
                    y: controlSpecimen.y
                    width: controlSpecimen.width
                    height: controlSpecimen.height
                    radius: controlSpecimen.radius
                    color: sample.berry
                    Text {
                        anchors.centerIn: parent
                        text: qsTr("적용")
                        color: sample.paper
                        font.family: preview.theme.fontFamily
                        font.pixelSize: preview.compact ? 11 : 13
                    }
                }
                Text {
                    visible: !preview.compact
                    x: 16
                    y: 40
                    width: parent.width - 86
                    text: qsTr("연결됨")
                    color: sample.secondary
                    font.family: preview.theme.fontFamily
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
                // A network status tile also exposes the independently chosen widget finish.
                MaterialSurface {
                    id: widgetSpecimen
                    objectName: "previewWidget"
                    anchors.right: parent.right
                    anchors.rightMargin: preview.compact ? 10 : 14
                    y: preview.compact ? 8 : 12
                    width: preview.compact ? 32 : 50
                    height: preview.compact ? 32 : 36
                    theme: sample
                    surfaceRole: "widget"
                    decorative: false
                    radius: Math.min(width / 2, height / 2, ThemeCatalog.roleRadius(sample,"widget",8))
                    color: sample.surfaceColor(false, "widget")
                    border.width: 1
                    border.color: sample.stroke
                    Row {
                        anchors.centerIn: parent
                        height: 14
                        spacing: 3
                        Repeater {
                            model: 3
                            Rectangle {
                                required property int index
                                width: preview.compact ? 3 : 4
                                height: 6 + index * 4
                                y: 14 - height
                                radius: 1.5
                                color: sample.berry
                            }
                        }
                    }
                }
            }
            MaterialSurface {
                id: dockSpecimen
                objectName: "previewDock"
                x: parent.width * 0.25
                y: parent.height - height - (preview.compact ? 8 : 12)
                width: parent.width * 0.5
                height: preview.compact ? 14 : 28
                theme: sample
                surfaceRole: "dock"
                color: sample.surfaceColor(preview.simulatedBackdrop, "dock")
                radius: Math.min(height / 2, ThemeCatalog.roleRadius(sample,"dock",height) * (preview.compact ? 0.5 : 1))
                decorative: false
                SurfaceShadow {
                    theme: sample
                    dark: sample.isDark
                    cornerRadius: dockSpecimen.radius
                    depth: 0.55
                }
                Row {
                    anchors.centerIn: parent
                    spacing: preview.compact ? 9 : 17
                    Repeater {
                        model: 3
                        Rectangle {
                            width: preview.compact ? 6 : 12
                            height: width
                            radius: width * 0.36
                            color: sample.berry
                            opacity: 0.80
                        }
                    }
                }
            }
        }
    }
}
