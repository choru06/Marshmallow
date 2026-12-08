pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "AppearanceColors.js" as AppearanceColors
import "ThemeCatalog.js" as ThemeCatalog
import "PreviewPolicy.js" as Policy

// The exact same colour resolver is used by Config for the live shell.
Rectangle {
    id: preview
    required property var theme
    required property var samplePalette
    property string title: ""
    property string seed: "#934358"
    property bool custom: false
    property var values: null
    // New studio callers provide the complete draft. Keep values + seed for
    // the original accent editor without replacing the new draft's own accent.
    property var themeOptions: null
    property bool dark: ThemeCatalog.luminance(samplePalette.paper) < 0.35
    property int cornerRadius: 16
    readonly property var previewOptions: Policy.options(themeOptions !== null ? themeOptions
        : Object.assign({}, values || {}, {
            colorMode: values ? values.colorMode : custom ? "accent" : "palette", customAccent: seed}),
        theme.highContrast, theme.reduceTransparency)
    readonly property string previewColorMode: Policy.mode(previewOptions)
    readonly property string requestedSeed: themeOptions !== null && typeof themeOptions.customAccent === "string"
        ? themeOptions.customAccent : seed
    readonly property var resolvedPalette: ThemeCatalog.resolvePalette(samplePalette, previewOptions, dark)
    readonly property bool glassInk: Policy.glassInk(previewOptions)
    readonly property color resolvedAccent: glassInk
        ? Qt.tint(resolvedPalette.berry, Qt.rgba(resolvedInk.r, resolvedInk.g, resolvedInk.b, 0.57)) : resolvedPalette.berry
    readonly property color resolvedInk: resolvedPalette.ink
    readonly property color resolvedSecondary: glassInk
        ? Qt.tint(resolvedPalette.secondary, Qt.rgba(resolvedInk.r, resolvedInk.g, resolvedInk.b, 0.65)) : resolvedPalette.secondary
    readonly property var colors: ({accent: resolvedAccent, tint: resolvedPalette.tint,
        contrast: AppearanceColors.minimumContrast(String(resolvedAccent), ThemeCatalog.textBackgrounds(resolvedPalette, previewOptions)),
        adjusted: AppearanceColors.normalizeHex(String(resolvedAccent)) !== AppearanceColors.normalizeHex(requestedSeed)})
    readonly property real contrastRatio: colors.contrast
    // The numeric audit and sample must change together; interpolating ink
    // and background independently can depict an unreported intermediate pair.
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
            color: preview.resolvedSecondary
            font.family: preview.theme.fontFamily
            font.pixelSize: preview.theme.typeScale.caption
            elide: Text.ElideRight
        }
        Text {
            Layout.fillWidth: true
            text: "마시멜로 Aa"
            color: preview.resolvedInk
            font.family: preview.theme.fontFamily
            font.variableAxes: preview.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: 17
            elide: Text.ElideRight
        }
        Rectangle {
            objectName: "accentPreviewSelection"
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
                objectName: "accentPreviewSelectionInk"
                text: "선택한 항목"
                color: preview.colors.accent
                font.family: preview.theme.fontFamily
                font.pixelSize: 14
                elide: Text.ElideRight
            }
        }
        Rectangle {
            objectName: "accentPreviewAction"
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
            color: preview.resolvedSecondary
            font.family: preview.theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
        Text {
            Layout.fillWidth: true
            visible: preview.custom && preview.colors.adjusted
            text: "읽기 좋게 밝기를 조정했어요"
            color: preview.resolvedSecondary
            font.family: preview.theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
    }
}
