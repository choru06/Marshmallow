import QtQuick
Item {
    required property var theme
    property var notificationState: null
    property bool blurAvailable: false
    property string selectedSection: "appearance"
    signal switchNotifier(bool toShell)
    signal openMotionSettings()
    implicitHeight: 500
    Rectangle { anchors.fill: parent; color: theme.card; radius: 16 }
}
