import QtQuick

Rectangle {
    required property var theme
    color: theme.card
    // Opaque native material tone; no compositor blur dependency.
    border.width: theme.highContrast || (theme.cardMaterial && theme.cardMaterial !== "milk") ? 1 : 0
    border.color: theme.accent
    radius: Math.min(theme.radius, width / 2, height / 2)
}
