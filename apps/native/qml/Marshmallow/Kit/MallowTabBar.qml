import QtQuick
import QtQuick.Controls

TabBar {
    id: control
    required property var theme
    spacing: 4
    padding: 4
    background: Rectangle {
        color: control.theme.card
        radius: Math.min(control.theme.radius, width / 2, height / 2)
    }
}
