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
    // Only an explicit audit sample simulates the backdrop; never claim to
    // reproduce compositor blur or capture a real desktop.
    property string backdropSample: "opaque"
    readonly property bool simulatedBackdrop: backdropSample === "black" || backdropSample === "white"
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
    function colorForMaterial(material) { return ThemeCatalog.surfaceTone(samplePalette, material); }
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
        // Only panel and dock use compositor backdrop regions in the shell.
        function surfaceColor(blurAvailable, role) {
            const selected = preview.materialForRole(role);
            const body = ThemeCatalog.rgb(preview.colorForMaterial(selected));
            const alpha = ThemeCatalog.surfaceAlpha(selected,preview.previewOptions,
                preview.simulatedBackdrop && blurAvailable === true && (role === "panel" || role === "dock"));
            return Qt.rgba(body[0]/255,body[1]/255,body[2]/255,alpha);
        }
    }

    Rectangle {
        anchors.fill: parent
        radius: preview.compact ? 14 : 20
        color: preview.backdropSample === "black" ? "#000000"
            : preview.backdropSample === "white" ? "#FFFFFF" : sample.wallpaper
    }
    Rectangle {
        width: parent.width * 0.66
        height: width
        radius: width / 2
        x: parent.width * 0.56
        y: -height * 0.62
        color: sample.tint
        visible: !preview.simulatedBackdrop
        opacity: 0.72
    }
    Rectangle {
        width: parent.width * 0.60
        height: width
        radius: width / 2
        x: -width * 0.42
        y: parent.height * 0.54
        color: sample.paper
        visible: !preview.simulatedBackdrop
        opacity: 0.34
    }
    MaterialSurface {
        id: specimen
        objectName: "previewPanel"
        x: preview.compact ? 11 : 16
        y: preview.compact ? 14 : 24
        width: parent.width - 2 * x
        height: preview.compact ? 76 : 94
        theme: sample
        surfaceRole: "panel"
        radius: Math.min(sample.surfaceRoundness, height / 2)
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
            text: preview.compact ? "09:41" : "포근한 하루"
            color: sample.ink
            font.family: preview.theme.fontFamily
            font.variableAxes: preview.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: preview.compact ? 15 : 19
            elide: Text.ElideRight
        }
        MaterialSurface {
            objectName: "previewControl"
            x: preview.compact ? 12 : 16
            y: preview.compact ? 40 : 52
            width: preview.compact ? Math.min(54, parent.width * 0.38) : Math.min(94, parent.width * 0.43)
            height: preview.compact ? 23 : 28
            theme: sample
            surfaceRole: "control"
            decorative: false
            radius: Math.min(sample.surfaceRoundness, height / 2)
            color: sample.surfaceColor(false, "control")
            border.width: 1
            border.color: sample.stroke
            Text {
                anchors.centerIn: parent
                text: preview.compact ? "♥" : "좋아요  ♥"
                color: sample.berry
                font.family: preview.theme.fontFamily
                font.pixelSize: preview.compact ? 10 : 11
            }
        }
        // A tiny, static face lets the recipe read as a friendly object at a glance.
        MaterialSurface {
            id: widgetSpecimen
            objectName: "previewWidget"
            anchors.right: parent.right
            anchors.rightMargin: preview.compact ? 10 : 14
            anchors.verticalCenter: parent.verticalCenter
            width: preview.compact ? 32 : 50
            height: preview.compact ? 32 : 46
            theme: sample
            surfaceRole: "widget"
            decorative: false
            radius: height * 0.36
            color: sample.surfaceColor(false, "widget")
            border.width: 1
            border.color: sample.stroke
            Repeater {
                model: [0.32, 0.68]
                Rectangle {
                    required property real modelData
                    x: widgetSpecimen.width * modelData - width / 2
                    y: widgetSpecimen.height * 0.4
                    width: preview.compact ? 3 : 4
                    height: preview.compact ? 4 : 5
                    radius: width / 2
                    color: sample.ink
                }
            }
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                y: parent.height * 0.65
                width: preview.compact ? 5 : 8
                height: 2
                radius: 1
                color: sample.ink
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
        radius: height / 2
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
