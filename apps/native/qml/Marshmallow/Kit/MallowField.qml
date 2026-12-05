import QtQuick
import QtQuick.Controls

TextField {
    id: field
    required property var theme
    implicitHeight: Math.max(theme.target, contentHeight + 20)
    padding: 12
    color: theme.ink
    placeholderTextColor: theme.muted
    selectionColor: theme.tint
    selectedTextColor: theme.ink
    font.pixelSize: theme.body
    selectByMouse: true
    background: Rectangle {
        color: field.theme.view
        radius: Math.min(field.theme.radius, width / 2, height / 2)
        border.width: field.activeFocus ? 2 : 1
        border.color: field.activeFocus ? field.theme.accent : field.theme.tint
    }
}
