import QtQuick
Item {
    required property var theme
    implicitHeight: 900
    Rectangle { anchors.fill: parent; color: theme.card; radius: 16 }
}
