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
    // A measured contrast below a threshold must never round up to it.
    function contrastText(ratio) {
        if (!Number.isFinite(ratio) || ratio < 1 || ratio > 21) return "—";
        return (Math.floor(ratio * 10) / 10).toFixed(1);
    }
    readonly property string contrastReadout: contrastText(contrastRatio)
    readonly property real minimumReadWidth: 28 + Math.max(132,
        headlineMetrics.advanceWidth, actionMetrics.advanceWidth + 20,
        selectionMetrics.advanceWidth + 20, contrastMetrics.advanceWidth)
    TextMetrics { id: headlineMetrics; font: headline.font; text: headline.text }
    TextMetrics { id: actionMetrics; font: actionLabel.font; text: actionLabel.text }
    TextMetrics { id: selectionMetrics; font: selectionLabel.font; text: selectionLabel.text }
    TextMetrics { id: contrastMetrics; font: contrastLabel.font; text: contrastLabel.text }
    // The numeric audit and sample must change together; interpolating ink
    // and background independently can depict an unreported intermediate pair.
    implicitHeight: contents.implicitHeight + 28
    radius: Math.min(cornerRadius, width / 2, height / 2)
    color: resolvedPalette.paper
    Accessible.role: Accessible.Grouping
    Accessible.name: title + " 강조색 미리보기, 최소 대비 " + contrastReadout + " 대 1"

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
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
        Text {
            id: headline
            objectName: "accentPreviewHeadline"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: "마시멜로 Aa"
            color: preview.resolvedInk
            font.family: preview.theme.fontFamily
            font.variableAxes: preview.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: preview.theme.typeScale.body
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
        Rectangle {
            objectName: "accentPreviewSelection"
            Layout.fillWidth: true
            implicitHeight: Math.max(48, selectionLabel.contentHeight + 20)
            radius: Math.min(preview.cornerRadius, height / 2)
            color: preview.colors.tint
            Text {
                id: selectionLabel
                // Height follows wrapped text, not the height of the face
                // which in turn follows this label's contentHeight.
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                objectName: "accentPreviewSelectionInk"
                text: "선택한 항목"
                color: preview.colors.accent
                font.family: preview.theme.fontFamily
                font.pixelSize: preview.theme.typeScale.control
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
            }
        }
        Rectangle {
            objectName: "accentPreviewAction"
            Layout.fillWidth: true
            implicitHeight: Math.max(48, actionLabel.contentHeight + 20)
            radius: Math.min(preview.cornerRadius, height / 2)
            color: preview.colors.accent
            Text {
                id: actionLabel
                objectName: "accentPreviewActionInk"
                // Height follows wrapped text, not the height of the face
                // which in turn follows this label's contentHeight.
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                text: "확인"
                color: preview.resolvedPalette.paper
                font.family: preview.theme.fontFamily
                font.variableAxes: preview.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: preview.theme.typeScale.control
            }
        }
        Text {
            id: contrastLabel
            objectName: "accentPreviewContrast"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: "최소 대비 " + preview.contrastReadout + ":1"
            color: preview.resolvedSecondary
            font.family: preview.theme.fontFamily
            font.pixelSize: preview.theme.typeScale.caption
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
        Text {
            Layout.fillWidth: true
            visible: preview.custom && preview.colors.adjusted
            text: "읽기 좋게 밝기를 조정했어요"
            color: preview.resolvedSecondary
            font.family: preview.theme.fontFamily
            font.pixelSize: preview.theme.typeScale.caption
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
    }
}
