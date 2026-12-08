import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

TextField {
    id: field
    required property var theme
    // Keep the native implicit width stable as the user types.
    implicitHeight: Math.max(theme.target, contentHeight + topPadding + bottomPadding)
    Layout.minimumWidth: theme.target
    Layout.minimumHeight: implicitHeight
    padding: 12
    color: enabled ? theme.ink : theme.muted
    placeholderTextColor: theme.muted
    // Use the same contrast-checked selection pair as the window palette.
    selectionColor: theme.accent
    selectedTextColor: theme.onAccent
    font.pixelSize: theme.body
    selectByMouse: true
    background: MallowInputWell {
        theme: field.theme
        focused: field.activeFocus
        interactive: field.enabled && !field.readOnly
    }
}
