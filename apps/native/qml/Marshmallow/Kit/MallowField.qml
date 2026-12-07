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
    selectionColor: theme.tint
    selectedTextColor: theme.ink
    font.pixelSize: theme.body
    selectByMouse: true
    background: Rectangle {
        color: field.theme.view
        radius: Math.min(field.theme.radius, width / 2, height / 2)
        border.width: field.enabled && field.activeFocus ? 2 : 1
        // High contrast requires the idle boundary to remain identifiable.
        border.color: field.enabled && field.activeFocus ? field.theme.accent
            : field.theme.highContrast || !field.enabled ? field.theme.muted : field.theme.tint
        // Keep the usual soft transition; high contrast and reduced motion
        // switch immediately instead of interpolating semantic colors.
        Behavior on border.width {
            enabled: field.theme.motionSpatial === true && !field.theme.highContrast && field.enabled
            NumberAnimation { duration: field.theme.releaseMs || 0; easing.type: Easing.OutCubic }
        }
        Behavior on border.color {
            enabled: field.theme.motionSpatial === true && !field.theme.highContrast && field.enabled
            ColorAnimation { duration: field.theme.releaseMs || 0; easing.type: Easing.OutCubic }
        }
    }
}
