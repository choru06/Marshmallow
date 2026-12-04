import QtQuick
import QtQuick.Controls

Switch {
    id: control
    required property var theme
    implicitHeight: Math.max(theme.target, contentItem.implicitHeight + topPadding + bottomPadding)
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    padding: 8
    spacing: 8
    focusPolicy: Qt.StrongFocus
    font.pixelSize: theme.body

    indicator: Rectangle {
        width: 48
        height: 28
        x: control.mirrored ? control.leftPadding : control.width - control.rightPadding - width
        y: (control.height - height) / 2
        radius: height / 2
        color: control.checked ? control.theme.accent : control.theme.tint
        border.width: 1
        border.color: control.theme.accent
        Rectangle {
            width: 20
            height: 20
            radius: 10
            y: 4
            x: (control.checked !== control.mirrored) ? parent.width - width - 4 : 4
            color: control.checked ? control.theme.onAccent : control.theme.ink
        }
    }
    contentItem: Text {
        textFormat: Text.PlainText
        text: control.text
        font: control.font
        color: control.theme.ink
        verticalAlignment: Text.AlignVCenter
        leftPadding: control.mirrored ? control.indicator.width + control.spacing : 0
        rightPadding: control.mirrored ? 0 : control.indicator.width + control.spacing
        elide: Text.ElideRight
    }
    background: Rectangle {
        color: control.theme.card
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        border.width: control.visualFocus ? 2 : 0
        border.color: control.theme.accent
    }
}
