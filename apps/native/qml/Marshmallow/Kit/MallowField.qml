import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

TextField {
    id: field
    required property var theme
    // Keep the native implicit width stable as the user types.
    implicitHeight: Math.max(theme.target, contentHeight + 20)
    Layout.minimumWidth: theme.target
    Layout.minimumHeight: theme.target
    padding: 12
    color: theme.ink
    placeholderTextColor: theme.muted
    // Use the same contrast-checked selection pair as the window palette.
    selectionColor: theme.accent
    selectedTextColor: theme.onAccent
    font.pixelSize: theme.body
    selectByMouse: true
    background: Rectangle {
        color: field.theme.view
        radius: Math.min(field.theme.radius, width / 2, height / 2)
        border.width: field.activeFocus ? 2 : 1
        border.color: field.activeFocus ? field.theme.accent : field.theme.tint
        // Focus ring eases in from the current value; thickness stays instant
        // under reduced motion, colour never overshoots.
        Behavior on border.width {
            enabled: field.theme.motionSpatial === true
            NumberAnimation { duration: field.theme.releaseMs || 0; easing.type: Easing.OutCubic }
        }
        Behavior on border.color {
            ColorAnimation { duration: field.theme.releaseMs || 0; easing.type: Easing.OutCubic }
        }
    }
}
