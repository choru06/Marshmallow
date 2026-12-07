import QtQuick
import QtQuick.Controls

TextArea {
    id: control
    required property var theme
    color: enabled ? theme.ink : theme.muted
    placeholderTextColor: theme.muted
    selectionColor: theme.tint
    selectedTextColor: theme.ink
    font.pixelSize: theme.body
    wrapMode: TextEdit.Wrap
    textFormat: TextEdit.PlainText
    selectByMouse: true
    padding: 12
    background: Rectangle {
        color: control.theme.view
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        border.width: control.enabled && control.activeFocus ? 2 : 1
        border.color: control.enabled && control.activeFocus ? control.theme.accent
            : control.theme.highContrast || !control.enabled ? control.theme.muted : control.theme.tint
    }
}
