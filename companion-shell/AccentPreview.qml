pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "AppearanceColors.js" as AppearanceColors
import "ThemeCatalog.js" as ThemeCatalog

// The exact same colour resolver is used by Config for the live shell.
Rectangle {
    id: preview
    required property var theme
    required property var samplePalette
    property string title: ""
    property string seed: "#934358"
    property bool custom: false
    // Studio passes the complete material/color composition; legacy standalone
    // callers can still preview just an accent against the supplied palette.
    property var themeOptions: null
    property bool dark: AppearanceColors.luminance(samplePalette.paper) < 0.35
    property int cornerRadius: 16
    readonly property var resolvedPalette: themeOptions ? ThemeCatalog.resolvePalette(samplePalette, themeOptions, dark) : samplePalette
    readonly property var colors: {
        if (!themeOptions) return custom ? AppearanceColors.paletteAccent(seed, samplePalette)
            : {accent: samplePalette.berry, tint: samplePalette.tint,
                contrast: AppearanceColors.minimumContrast(samplePalette.berry, [samplePalette.paper, samplePalette.card, samplePalette.tint]), adjusted: false};
        const palette = resolvedPalette;
        const glassInk = [undefined].concat(ThemeCatalog.surfaceRoles)
            .some(role => ThemeCatalog.isTranslucent(ThemeCatalog.effectiveMaterial(themeOptions, role)));
        const accent = !themeOptions.customColorsEnabled && themeOptions.accentMode !== "custom" && glassInk
            ? ThemeCatalog.mix(palette.berry, palette.ink, 0.57) : palette.berry;
        return {accent: accent, tint: palette.tint,
            contrast: AppearanceColors.minimumContrast(accent, ThemeCatalog.textBackgrounds(palette, themeOptions)),
            adjusted: AppearanceColors.normalizeHex(String(accent)) !== AppearanceColors.normalizeHex(seed)};
    }
    readonly property real contrastRatio: colors.contrast
    implicitHeight: contents.implicitHeight + 28
    radius: Math.min(cornerRadius, width / 2, height / 2)
    color: resolvedPalette.paper
    Accessible.role: Accessible.Grouping
    Accessible.name: title + " 강조색 미리보기, 최소 대비 " + contrastRatio.toFixed(1) + " 대 1"

    ColumnLayout {
        id: contents
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.margins: 14
        spacing: 10
        Text {
            Layout.fillWidth: true
            text: preview.title
            color: preview.resolvedPalette.secondary
            font.family: preview.theme.fontFamily
            font.pixelSize: preview.theme.typeScale.caption
            elide: Text.ElideRight
        }
        Text {
            Layout.fillWidth: true
            text: "마시멜로 Aa"
            color: preview.resolvedPalette.ink
            font.family: preview.theme.fontFamily
            font.variableAxes: preview.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: 17
            elide: Text.ElideRight
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 44
            radius: Math.min(preview.cornerRadius, height / 2)
            color: preview.colors.tint
            Text {
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                text: "선택한 항목"
                color: preview.colors.accent
                font.family: preview.theme.fontFamily
                font.pixelSize: 14
                elide: Text.ElideRight
            }
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 48
            radius: Math.min(preview.cornerRadius, height / 2)
            color: preview.colors.accent
            Text {
                anchors.centerIn: parent
                text: "확인"
                color: preview.resolvedPalette.paper
                font.family: preview.theme.fontFamily
                font.variableAxes: preview.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: 15
            }
        }
        Text {
            Layout.fillWidth: true
            text: "최소 대비 " + preview.contrastRatio.toFixed(1) + ":1"
            color: preview.resolvedPalette.secondary
            font.family: preview.theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
        Text {
            Layout.fillWidth: true
            visible: preview.custom && preview.colors.adjusted
            text: "읽기 좋게 밝기를 조정했어요"
            color: preview.resolvedPalette.secondary
            font.family: preview.theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
    }
}
