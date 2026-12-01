import QtQuick
import Quickshell
import Quickshell.Wayland

PanelWindow {
    id: corner
    required property var targetScreen
    required property var theme
    required property int quadrant
    screen: targetScreen
    anchors.left: quadrant === 0 || quadrant === 3
    anchors.top: quadrant < 2
    anchors.right: quadrant === 1 || quadrant === 2
    anchors.bottom: quadrant >= 2
    implicitWidth: Math.max(1, Math.min(96, theme.edgeRadius))
    implicitHeight: implicitWidth
    visible: theme.roundedEdges && theme.edgeRadius > 0
    color: "transparent"
    exclusionMode: ExclusionMode.Ignore
    mask: Region {}
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "marshmallow-corner"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    Canvas {
        anchors.fill: parent
        antialiasing: true
        rotation: corner.quadrant * 90
        property color ink: corner.theme.edgeColor
        onInkChanged: requestPaint()
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            const p = getContext("2d");
            p.reset();
            p.fillStyle = ink;
            p.beginPath();
            p.moveTo(0, 0);
            p.lineTo(width, 0);
            p.arc(width, height, width, -Math.PI / 2, -Math.PI, true);
            p.closePath();
            p.fill();
        }
    }
}
