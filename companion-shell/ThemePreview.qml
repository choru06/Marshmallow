pragma ComponentBehavior: Bound
import QtQuick
import "ThemeCatalog.js" as ThemeCatalog

// A small, real material composition. It uses the same renderer as shell surfaces.
Item {
    id: preview
    required property var theme
    required property var values
    property bool compact: false
    readonly property bool dark: values.appearanceMode === "dark" ? true
                                : values.appearanceMode === "light" ? false : theme.isDark
    readonly property var basePalette: {
        const palettes = dark && theme.darkPalettes ? theme.darkPalettes : theme.lightPalettes;
        return palettes[values.flavour] || palettes.Strawberry;
    }
    readonly property var samplePalette: ThemeCatalog.resolvePalette(basePalette, values, dark)
    function colorForMaterial(material) { return ThemeCatalog.surfaceTone(samplePalette, material); }
    readonly property alias sampleTheme: sample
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
        readonly property bool customColorsEnabled: preview.values.customColorsEnabled === true
        readonly property color berry: !customColorsEnabled && (material === "translucent" || material === "glass")
            ? Qt.tint(preview.samplePalette.berry, Qt.rgba(ink.r, ink.g, ink.b, 0.57)) : preview.samplePalette.berry
        readonly property color ink: preview.samplePalette.ink
        readonly property color secondary: !customColorsEnabled && (material === "translucent" || material === "glass")
            ? Qt.tint(preview.samplePalette.secondary, Qt.rgba(ink.r, ink.g, ink.b, 0.65)) : preview.samplePalette.secondary
        readonly property color wallpaper: preview.samplePalette.wallpaper
        readonly property color stroke: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.24))
        readonly property color hover: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.08))
        readonly property color pressed: Qt.tint(tint, Qt.rgba(berry.r, berry.g, berry.b, 0.15))
        readonly property string material: preview.values.material || "milk"
        readonly property string decoration: preview.values.decoration || "none"
        readonly property int surfaceRoundness: preview.values.surfaceRoundness === undefined ? 24 : preview.values.surfaceRoundness
        readonly property int radius: surfaceRoundness
        readonly property int glossStrength: preview.values.glossStrength === undefined ? 60 : preview.values.glossStrength
        readonly property int textureStrength: preview.values.textureStrength === undefined ? 45 : preview.values.textureStrength
        readonly property int decorationStrength: preview.values.decorationStrength === undefined ? 40 : preview.values.decorationStrength
        readonly property int shadowStrength: preview.values.shadowStrength === undefined ? 55 : preview.values.shadowStrength
        readonly property int opacityPercent: preview.values.opacityPercent || 90
        readonly property bool motionEnabled: false
        readonly property bool reducedMotion: true
        readonly property real motionStrength: 0
        readonly property int travel: 0
        readonly property string fontFamily: preview.theme.fontFamily
        function duration(ms) { return 0; }
        function fontAxes(weight) { return preview.theme.fontAxes(weight); }
        function surfaceColor(blurAvailable) { return preview.colorForMaterial(material); }
    }

    Rectangle {
        anchors.fill: parent
        radius: preview.compact ? 14 : 20
        color: sample.wallpaper
    }
    Rectangle {
        width: parent.width * 0.66
        height: width
        radius: width / 2
        x: parent.width * 0.56
        y: -height * 0.62
        color: sample.tint
        opacity: 0.72
    }
    Rectangle {
        width: parent.width * 0.60
        height: width
        radius: width / 2
        x: -width * 0.42
        y: parent.height * 0.54
        color: sample.paper
        opacity: 0.34
    }
    MaterialSurface {
        id: specimen
        x: preview.compact ? 11 : 16
        y: preview.compact ? 14 : 24
        width: parent.width - 2 * x
        height: preview.compact ? 76 : 94
        theme: sample
        radius: Math.min(sample.surfaceRoundness, height / 2)
        color: sample.surfaceColor(false)
        SurfaceShadow {
            objectName: "previewSurfaceShadow"
            theme: sample
            dark: sample.isDark
            cornerRadius: specimen.radius
        }
        Text {
            x: preview.compact ? 12 : 16
            y: preview.compact ? 11 : 15
            width: parent.width - (preview.compact ? 54 : 88)
            text: preview.compact ? "09:41" : "포근한 하루"
            color: sample.ink
            font.family: preview.theme.fontFamily
            font.variableAxes: preview.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: preview.compact ? 15 : 19
            elide: Text.ElideRight
        }
        Rectangle {
            x: preview.compact ? 12 : 16
            y: preview.compact ? 35 : 47
            width: preview.compact ? parent.width * 0.32 : Math.min(98, parent.width * 0.44)
            height: preview.compact ? 5 : 8
            radius: height / 2
            color: sample.tint
        }
        Rectangle {
            visible: !preview.compact
            x: 16
            y: 62
            width: Math.min(66, parent.width * 0.30)
            height: 6
            radius: 3
            color: sample.tint
        }
        // A tiny, static face lets the recipe read as a friendly object at a glance.
        Item {
            anchors.right: parent.right
            anchors.rightMargin: preview.compact ? 12 : 18
            anchors.verticalCenter: parent.verticalCenter
            width: preview.compact ? 29 : 48
            height: preview.compact ? 25 : 42
            Rectangle {
                anchors.fill: parent
                radius: height * 0.42
                color: sample.tint
                border.width: 1
                border.color: Qt.rgba(sample.berry.r, sample.berry.g, sample.berry.b, 0.22)
            }
            Repeater {
                model: [0.32, 0.68]
                Rectangle {
                    required property real modelData
                    x: parent.width * modelData - width / 2
                    y: parent.height * 0.4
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
        x: parent.width * 0.25
        y: parent.height - height - (preview.compact ? 8 : 12)
        width: parent.width * 0.5
        height: preview.compact ? 14 : 28
        theme: sample
        color: sample.surfaceColor(false)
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
