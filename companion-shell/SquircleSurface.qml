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
    readonly property real edgeLeft: inset
    readonly property real edgeRight: width - inset
    readonly property real edgeTop: inset
    readonly property real edgeBottom: height - inset
    Shape {
        anchors.fill: parent
        ShapePath {
            fillColor: surface.color
            strokeColor: surface.stroke
            strokeWidth: surface.strokeWidth
            startX: surface.edgeLeft + surface.r; startY: surface.edgeTop
            PathLine { x: surface.edgeRight - surface.r; y: surface.edgeTop }
            PathCubic {
                control1X: surface.edgeRight - surface.r * 0.45; control1Y: surface.edgeTop
                control2X: surface.edgeRight - surface.r * 0.18; control2Y: surface.edgeTop
                x: surface.edgeRight - surface.r * 0.10; y: surface.edgeTop + surface.r * 0.10
            }
            PathCubic {
                control1X: surface.edgeRight; control1Y: surface.edgeTop + surface.r * 0.18
                control2X: surface.edgeRight; control2Y: surface.edgeTop + surface.r * 0.45
                x: surface.edgeRight; y: surface.edgeTop + surface.r
            }
            PathLine { x: surface.edgeRight; y: surface.edgeBottom - surface.r }
            PathCubic {
                control1X: surface.edgeRight; control1Y: surface.edgeBottom - surface.r * 0.45
                control2X: surface.edgeRight; control2Y: surface.edgeBottom - surface.r * 0.18
                x: surface.edgeRight - surface.r * 0.10; y: surface.edgeBottom - surface.r * 0.10
            }
            PathCubic {
                control1X: surface.edgeRight - surface.r * 0.18; control1Y: surface.edgeBottom
                control2X: surface.edgeRight - surface.r * 0.45; control2Y: surface.edgeBottom
                x: surface.edgeRight - surface.r; y: surface.edgeBottom
            }
            PathLine { x: surface.edgeLeft + surface.r; y: surface.edgeBottom }
            PathCubic {
                control1X: surface.edgeLeft + surface.r * 0.45; control1Y: surface.edgeBottom
                control2X: surface.edgeLeft + surface.r * 0.18; control2Y: surface.edgeBottom
                x: surface.edgeLeft + surface.r * 0.10; y: surface.edgeBottom - surface.r * 0.10
            }
            PathCubic {
                control1X: surface.edgeLeft; control1Y: surface.edgeBottom - surface.r * 0.18
                control2X: surface.edgeLeft; control2Y: surface.edgeBottom - surface.r * 0.45
                x: surface.edgeLeft; y: surface.edgeBottom - surface.r
            }
            PathLine { x: surface.edgeLeft; y: surface.edgeTop + surface.r }
            PathCubic {
                control1X: surface.edgeLeft; control1Y: surface.edgeTop + surface.r * 0.45
                control2X: surface.edgeLeft; control2Y: surface.edgeTop + surface.r * 0.18
                x: surface.edgeLeft + surface.r * 0.10; y: surface.edgeTop + surface.r * 0.10
            }
            PathCubic {
                control1X: surface.edgeLeft + surface.r * 0.18; control1Y: surface.edgeTop
                control2X: surface.edgeLeft + surface.r * 0.45; control2Y: surface.edgeTop
                x: surface.edgeLeft + surface.r; y: surface.edgeTop
            }
        }
    }
}
