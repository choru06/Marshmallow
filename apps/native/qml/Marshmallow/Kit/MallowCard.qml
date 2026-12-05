import QtQuick

Rectangle {
    required property var theme
    color: theme.card
    radius: Math.min(theme.radius, width / 2, height / 2)
}
