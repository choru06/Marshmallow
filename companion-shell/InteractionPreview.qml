pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

// Use the real shell button and typography so changes can be judged in place.
Rectangle {
    id: preview
    required property var theme
    readonly property bool stacked: width < sample.implicitWidth + demo.implicitWidth + 40
    implicitHeight: content.implicitHeight + 24
    radius: Math.max(4, Math.min(theme.radius, 20))
    color: theme.card

    GridLayout {
        columns: preview.stacked ? 1 : 2
        rowSpacing: 8
        columnSpacing: 12
        id: content
        anchors.fill: parent
        anchors.margins: 12
        anchors.leftMargin: 16
        Text {
            id: sample
            objectName: "appearancePreviewSample"
            Layout.fillWidth: true
            text: "가나다 Aa 123"
            elide: Text.ElideRight
            color: preview.theme.ink
            font.family: preview.theme.fontFamily
            font.variableAxes: preview.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: preview.theme.typeScale.section
            Accessible.ignored: true
        }
        TouchButton {
            id: demo
            Layout.fillWidth: preview.stacked
            objectName: "appearancePreviewButton"
            theme: preview.theme
            Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
            text: "눌러 보기"
            strong: true
            Accessible.description: "현재 색상과 누름 반응의 견본. 설정은 바뀌지 않습니다."
        }
    }
}
