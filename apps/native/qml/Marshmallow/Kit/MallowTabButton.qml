import QtQuick
import QtQuick.Controls

TabButton {
    id: control
    required property var theme
    implicitHeight: Math.max(theme.target, contentItem.implicitHeight + topPadding + bottomPadding)
    implicitWidth: Math.max(theme.target, contentItem.implicitWidth + leftPadding + rightPadding)
    padding: 8
    focusPolicy: Qt.StrongFocus
    font.pixelSize: theme.body
    contentItem: Text {
        textFormat: Text.PlainText
        text: control.text
        font: control.font
        color: control.checked ? control.theme.onAccent : control.theme.ink
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle {
        color: control.checked ? control.theme.accent : control.hovered ? control.theme.tint : control.theme.card
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        border.width: control.visualFocus ? 2 : 0
        border.color: control.checked ? control.theme.onAccent : control.theme.accent
    }
}
