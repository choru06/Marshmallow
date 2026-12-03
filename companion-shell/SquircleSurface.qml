// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Shapes

// Vector-only continuous-curvature approximation. The two cubic segments
// per corner meet the straight edges with zero curvature. No compiled shader.
Item {
    id: surface
    property color color: "transparent"
    property color stroke: "transparent"
    property real strokeWidth: 0
    property real radius: 18
    readonly property real inset: strokeWidth / 2
    readonly property real r: Math.max(0, Math.min(radius, (width - strokeWidth) / 2, (height - strokeWidth) / 2))
    readonly property real left: inset
    readonly property real right: width - inset
    readonly property real top: inset
    readonly property real bottom: height - inset
    Shape {
        anchors.fill: parent
        ShapePath {
            fillColor: surface.color
            strokeColor: surface.stroke
            strokeWidth: surface.strokeWidth
            startX: surface.left + surface.r; startY: surface.top
            PathLine { x: surface.right - surface.r; y: surface.top }
            PathCubic {
                control1X: surface.right - surface.r * 0.45; control1Y: surface.top
                control2X: surface.right - surface.r * 0.18; control2Y: surface.top
                x: surface.right - surface.r * 0.10; y: surface.top + surface.r * 0.10
            }
            PathCubic {
                control1X: surface.right; control1Y: surface.top + surface.r * 0.18
                control2X: surface.right; control2Y: surface.top + surface.r * 0.45
                x: surface.right; y: surface.top + surface.r
            }
            PathLine { x: surface.right; y: surface.bottom - surface.r }
            PathCubic {
                control1X: surface.right; control1Y: surface.bottom - surface.r * 0.45
                control2X: surface.right; control2Y: surface.bottom - surface.r * 0.18
                x: surface.right - surface.r * 0.10; y: surface.bottom - surface.r * 0.10
            }
            PathCubic {
                control1X: surface.right - surface.r * 0.18; control1Y: surface.bottom
                control2X: surface.right - surface.r * 0.45; control2Y: surface.bottom
                x: surface.right - surface.r; y: surface.bottom
            }
            PathLine { x: surface.left + surface.r; y: surface.bottom }
            PathCubic {
                control1X: surface.left + surface.r * 0.45; control1Y: surface.bottom
                control2X: surface.left + surface.r * 0.18; control2Y: surface.bottom
                x: surface.left + surface.r * 0.10; y: surface.bottom - surface.r * 0.10
            }
            PathCubic {
                control1X: surface.left; control1Y: surface.bottom - surface.r * 0.18
                control2X: surface.left; control2Y: surface.bottom - surface.r * 0.45
                x: surface.left; y: surface.bottom - surface.r
            }
            PathLine { x: surface.left; y: surface.top + surface.r }
            PathCubic {
                control1X: surface.left; control1Y: surface.top + surface.r * 0.45
                control2X: surface.left; control2Y: surface.top + surface.r * 0.18
                x: surface.left + surface.r * 0.10; y: surface.top + surface.r * 0.10
            }
            PathCubic {
                control1X: surface.left + surface.r * 0.18; control1Y: surface.top
                control2X: surface.left + surface.r * 0.45; control2Y: surface.top
                x: surface.left + surface.r; y: surface.top
            }
        }
    }
}
