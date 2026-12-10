import QtQuick
import QtQuick.Controls

ApplicationWindow {
    id: window
    required property var host
    readonly property var theme: host.theme
    color: theme.window
    background: MallowMaterialSurface {
        theme: window.theme
        surfaceRole: "panel"
        material: theme.panelMaterial || "milk"
        color: theme.window
        radius: 0
        effectOpacity: theme.panelFxOpacity || 0
        readonly property bool mallowBackdrop: true
    }
    palette.window: theme.window
    palette.windowText: theme.ink
    palette.base: theme.view
    palette.text: theme.ink
    palette.button: theme.controlSurface || theme.card
    palette.buttonText: theme.ink
    palette.highlight: theme.accent
    palette.highlightedText: theme.onAccent
    font.family: theme.fontFamily
    font.pixelSize: theme.body
    minimumWidth: 320
    minimumHeight: 360
    width: 500
    height: 620
    visible: true
}
