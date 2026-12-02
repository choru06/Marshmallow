import QtQuick
Item {
    required property var theme
    property bool blurAvailable: false
    signal switchNotifier(bool toShell)
    signal openMotionSettings()
    implicitHeight: 500
    Rectangle { anchors.fill: parent; color: theme.card; radius: 16 }
}
