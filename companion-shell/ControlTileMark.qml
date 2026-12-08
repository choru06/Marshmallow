// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes

// Static, shape-based checked state. The tile owns all interaction and
// accessibility; this small garnish must never become a second control.
Rectangle {
    id: mark
    required property color markColor
    width: 11
    height: 11
    radius: width / 2
    antialiasing: true
    Accessible.ignored: true
    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: 1.5
            strokeColor: mark.markColor
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            startX: 2.8; startY: 5.6
            PathLine { x: 4.6; y: 7.4 }
            PathLine { x: 8.2; y: 3.7 }
        }
    }
}
