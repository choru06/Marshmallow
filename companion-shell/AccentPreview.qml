pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "AppearanceColors.js" as AppearanceColors
import "ThemeCatalog.js" as ThemeCatalog
import "PreviewPolicy.js" as Policy
import "design.js" as Design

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
    // The displayed lower bound must never round a failing ratio up to a
    // passing threshold (e.g. 4.49 -> 4.5). This is an accent audit, not a
    // certification of all the colours or rendered effects in the theme.
    function contrastText(ratio) {
        if (!Number.isFinite(ratio) || ratio < 1 || ratio > 21) return "확인 불가";
        return (Math.floor(ratio * 10) / 10).toFixed(1) + ":1";
    }
    function textScaleFor(draft, live) {
        const value = Number.isFinite(draft) ? draft : Number.isFinite(live) ? live : 1;
        return Math.max(0.9, Math.min(1.3, value));
    }
    readonly property real specimenScale: textScaleFor(previewOptions.textScale, theme.textScale)
    function scaledType(baseSize) { return Math.round(baseSize * specimenScale); }
    readonly property string contrastLabel: "강조색 최소 대비 " + contrastText(contrastRatio)
    readonly property real comparisonWidth: Math.max(175, Math.ceil(Math.max(
        sampleMetrics.advanceWidth, selectionMetrics.advanceWidth, auditMetrics.advanceWidth)) + 28)
    TextMetrics { id: sampleMetrics; text: sampleInk.text; font: sampleInk.font }
    TextMetrics { id: selectionMetrics; text: selectedInk.text; font: selectedInk.font }
    TextMetrics { id: auditMetrics; text: contrastAudit.text; font: contrastAudit.font }
    // The numeric audit and sample must change together; interpolating ink
    // and background independently can depict an unreported intermediate pair.
    implicitHeight: contents.implicitHeight + 28
    radius: Math.min(cornerRadius, width / 2, height / 2)
    color: resolvedPalette.paper
    Accessible.role: Accessible.Grouping
    Accessible.name: title + " 강조색 미리보기, " + contrastLabel

    ColumnLayout {
        id: contents
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.margins: 14
        spacing: 10
        Text {
            Layout.fillWidth: true
            objectName: "accentPreviewTitle"
            Layout.minimumWidth: 0
            text: preview.title
            color: preview.resolvedSecondary
            font.family: preview.theme.fontFamily
            font.pixelSize: preview.scaledType(Design.typeScale.caption)
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
        Text {
            Layout.fillWidth: true
            id: sampleInk
            objectName: "accentPreviewSpecimen"
            Layout.minimumWidth: 0
            text: "마시멜로 Aa"
            color: preview.resolvedInk
            font.family: preview.theme.fontFamily
            font.variableAxes: preview.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: preview.scaledType(Design.typeScale.body + 1)
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
        Rectangle {
            objectName: "accentPreviewSelection"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            implicitHeight: Math.max(48, selectedInk.implicitHeight + 16)
            radius: Math.min(preview.cornerRadius, width / 2, height / 2)
            color: preview.colors.tint
            Text {
                id: selectedInk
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
                font.pixelSize: preview.scaledType(Design.typeScale.control)
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
            }
        }
        Rectangle {
            objectName: "accentPreviewAction"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            implicitHeight: Math.max(48, actionInk.implicitHeight + 16)
            radius: Math.min(preview.cornerRadius, width / 2, height / 2)
            color: preview.colors.accent
            Text {
                id: actionInk
                objectName: "accentPreviewActionInk"
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                anchors.verticalCenter: parent.verticalCenter
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                text: "확인"
                color: preview.resolvedPalette.paper
                font.family: preview.theme.fontFamily
                font.variableAxes: preview.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: preview.scaledType(Design.typeScale.control)
            }
        }
        Text {
            Layout.fillWidth: true
            id: contrastAudit
            objectName: "accentPreviewAudit"
            Layout.minimumWidth: 0
            text: preview.contrastLabel
            color: preview.resolvedSecondary
            font.family: preview.theme.fontFamily
            font.features: ({"tnum": 1})
            font.pixelSize: preview.scaledType(Design.typeScale.caption)
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
        Text {
            Layout.fillWidth: true
            visible: preview.custom && preview.colors.adjusted
            Layout.minimumWidth: 0
            text: "읽기 좋게 밝기를 조정했어요"
            color: preview.resolvedSecondary
            font.family: preview.theme.fontFamily
            font.pixelSize: preview.scaledType(Design.typeScale.caption)
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
    }
}
