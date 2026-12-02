pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

// Use the real shell button and typography so changes can be judged in place.
Rectangle {
    id: preview
    required property var theme
    implicitHeight: content.implicitHeight + 32
    radius: 20
    color: theme.card

    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: "눌러 보는 견본"
                color: preview.theme.secondary
                font.family: preview.theme.fontFamily
                font.variableAxes: preview.theme.fontAxes(Font.Normal)
                font.pixelSize: preview.theme.typeScale.caption
                Accessible.role: Accessible.Heading
            }
            Text {
                text: preview.theme.palette.name + (preview.theme.isDark ? " · 밤" : " · 낮")
                color: preview.theme.secondary
                font.family: preview.theme.fontFamily
                font.variableAxes: preview.theme.fontAxes(Font.Normal)
                font.pixelSize: preview.theme.typeScale.caption
            }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: width >= 440 ? 2 : 1
            columnSpacing: 24
            rowSpacing: 14
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 8
                Text {
                    Layout.fillWidth: true
                    text: "가나다, 오늘도 편안하게"
                    wrapMode: Text.Wrap
                    color: preview.theme.ink
                    font.family: preview.theme.fontFamily
                    font.variableAxes: preview.theme.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: 22
                }
                Text {
                    Layout.fillWidth: true
                    text: "버튼을 눌러 반응을 확인하세요. 설정은 바뀌지 않아요."
                    wrapMode: Text.Wrap
                    color: preview.theme.secondary
                    font.family: preview.theme.fontFamily
                    font.variableAxes: preview.theme.fontAxes(Font.Normal)
                    font.pixelSize: preview.theme.typeScale.caption
                }
            }
            TouchButton {
                objectName: "appearancePreviewButton"
                theme: preview.theme
                Layout.alignment: Qt.AlignLeft | Qt.AlignVCenter
                text: "눌러 보기"
                strong: true
                Accessible.description: "현재 색상과 움직임의 버튼 견본"
            }
        }
    }
}
