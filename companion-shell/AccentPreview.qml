pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "AppearanceColors.js" as AppearanceColors

// The exact same colour resolver is used by Config for the live shell.
Rectangle {
    id: preview
    required property var theme
    required property var samplePalette
    property string title: ""
    property string seed: "#934358"
    property bool custom: false
    property int cornerRadius: 16
    readonly property var colors: custom ? AppearanceColors.paletteAccent(seed, samplePalette)
        : {accent: samplePalette.berry, tint: samplePalette.tint,
           contrast: AppearanceColors.minimumContrast(samplePalette.berry, [samplePalette.paper, samplePalette.card, samplePalette.tint]), adjusted: false}
    readonly property real contrastRatio: colors.contrast
    implicitHeight: contents.implicitHeight + 28
    radius: Math.min(cornerRadius, width / 2, height / 2)
    color: samplePalette.paper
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
            color: preview.samplePalette.secondary
            font.family: preview.theme.fontFamily
            font.pixelSize: preview.theme.typeScale.caption
            elide: Text.ElideRight
        }
        Text {
            Layout.fillWidth: true
            text: "마시멜로 Aa"
            color: preview.samplePalette.ink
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
                color: preview.samplePalette.paper
                font.family: preview.theme.fontFamily
                font.variableAxes: preview.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: 15
            }
        }
        Text {
            Layout.fillWidth: true
            text: "최소 대비 " + preview.contrastRatio.toFixed(1) + ":1"
            color: preview.samplePalette.secondary
            font.family: preview.theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
        Text {
            Layout.fillWidth: true
            visible: preview.custom && preview.colors.adjusted
            text: "읽기 좋게 밝기를 조정했어요"
            color: preview.samplePalette.secondary
            font.family: preview.theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
    }
}
