import QtQuick
import QtQuick.Controls

ApplicationWindow {
    id: window
    required property var host
    readonly property var theme: host.theme
    color: theme.window
    font.family: theme.fontFamily
    font.pixelSize: theme.body
    minimumWidth: 320
    minimumHeight: 360
    width: 500
    height: 620
    visible: true
}
