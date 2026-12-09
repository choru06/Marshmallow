// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Shapes

// Vector-only continuous-curvature approximation. The two cubic segments
// per corner meet at 45 degrees with matching tangent and curvature, and
// meet straight edges with zero curvature. No texture capture.
Item {
    id: surface
    property color color: "transparent"
    property color stroke: "transparent"
    property real strokeWidth: 0
    property real radius: 18
    // Keep the outline inside the available geometry even during a collapse.
    function safeStroke(requested, w, h) {
        return Number.isFinite(requested) && Number.isFinite(w) && Number.isFinite(h)
            ? Math.max(0, Math.min(requested, w, h)) : 0;
    }
    readonly property real effectiveStroke: safeStroke(strokeWidth, width, height)
    readonly property real inset: effectiveStroke / 2
    readonly property real r: Number.isFinite(radius) ? Math.max(0, Math.min(radius, (width - effectiveStroke) / 2, (height - effectiveStroke) / 2)) : 0
    readonly property real edgeLeft: inset
    readonly property real edgeRight: width - inset
    readonly property real edgeTop: inset
    readonly property real edgeBottom: height - inset
    Shape {
        objectName: "squircleShape"
        preferredRendererType: Shape.CurveRenderer
        anchors.fill: parent
        visible: surface.width > 0 && surface.height > 0
        Accessible.ignored: true
        ShapePath {
            fillColor: surface.color
            strokeColor: surface.effectiveStroke > 0 ? surface.stroke : "transparent"
            strokeWidth: surface.effectiveStroke > 0 ? surface.effectiveStroke : -1
            startX: surface.edgeLeft + surface.r; startY: surface.edgeTop
            PathLine { x: surface.edgeRight - surface.r; y: surface.edgeTop }
            PathCubic {
                control1X: surface.edgeRight - surface.r * 0.45; control1Y: surface.edgeTop
                control2X: surface.edgeRight - surface.r * 0.20; control2Y: surface.edgeTop
                x: surface.edgeRight - surface.r * 0.10; y: surface.edgeTop + surface.r * 0.10
            }
            PathCubic {
                control1X: surface.edgeRight; control1Y: surface.edgeTop + surface.r * 0.20
                control2X: surface.edgeRight; control2Y: surface.edgeTop + surface.r * 0.45
                x: surface.edgeRight; y: surface.edgeTop + surface.r
            }
            PathLine { x: surface.edgeRight; y: surface.edgeBottom - surface.r }
            PathCubic {
                control1X: surface.edgeRight; control1Y: surface.edgeBottom - surface.r * 0.45
                control2X: surface.edgeRight; control2Y: surface.edgeBottom - surface.r * 0.20
                x: surface.edgeRight - surface.r * 0.10; y: surface.edgeBottom - surface.r * 0.10
            }
            PathCubic {
                control1X: surface.edgeRight - surface.r * 0.20; control1Y: surface.edgeBottom
                control2X: surface.edgeRight - surface.r * 0.45; control2Y: surface.edgeBottom
                x: surface.edgeRight - surface.r; y: surface.edgeBottom
            }
            PathLine { x: surface.edgeLeft + surface.r; y: surface.edgeBottom }
            PathCubic {
                control1X: surface.edgeLeft + surface.r * 0.45; control1Y: surface.edgeBottom
                control2X: surface.edgeLeft + surface.r * 0.20; control2Y: surface.edgeBottom
                x: surface.edgeLeft + surface.r * 0.10; y: surface.edgeBottom - surface.r * 0.10
            }
            PathCubic {
                control1X: surface.edgeLeft; control1Y: surface.edgeBottom - surface.r * 0.20
                control2X: surface.edgeLeft; control2Y: surface.edgeBottom - surface.r * 0.45
                x: surface.edgeLeft; y: surface.edgeBottom - surface.r
            }
            PathLine { x: surface.edgeLeft; y: surface.edgeTop + surface.r }
            PathCubic {
                control1X: surface.edgeLeft; control1Y: surface.edgeTop + surface.r * 0.45
                control2X: surface.edgeLeft; control2Y: surface.edgeTop + surface.r * 0.20
                x: surface.edgeLeft + surface.r * 0.10; y: surface.edgeTop + surface.r * 0.10
            }
            PathCubic {
                control1X: surface.edgeLeft + surface.r * 0.20; control1Y: surface.edgeTop
                control2X: surface.edgeLeft + surface.r * 0.45; control2Y: surface.edgeTop
                x: surface.edgeLeft + surface.r; y: surface.edgeTop
            }
        }
    }
}
