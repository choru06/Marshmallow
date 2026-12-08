// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes

// A small sugar-ring dial, painted only while the compact timer is shown.
// The owner provides a validated snapshot; this item never runs a clock.
Item {
    id: dial
    required property var pose
    required property color foreground
    property bool highContrast: false
    implicitWidth: 18
    implicitHeight: 18
    Accessible.ignored: true

    // Circular track with the same tint as the existing progress tracks.
    Rectangle {
        anchors.centerIn: parent
        width: 16
        height: 16
        radius: 8
        color: "transparent"
        border.width: 2
        border.color: Qt.rgba(dial.foreground.r, dial.foreground.g,
            dial.foreground.b, dial.highContrast ? 0.55 : 0.25)
        antialiasing: true
    }

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        visible: dial.pose.sweep > 0 && dial.pose.sweep < 360
        ShapePath {
            strokeWidth: 2
            strokeColor: dial.foreground
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            PathAngleArc {
                centerX: 9; centerY: 9
                radiusX: 7; radiusY: 7
                startAngle: -90
                sweepAngle: dial.pose.sweep
            }
        }
    }

    // A whole ring has no overlapping caps at the seam.
    Rectangle {
        anchors.centerIn: parent
        visible: dial.pose.sweep >= 360
        width: 16
        height: 16
        radius: 8
        color: "transparent"
        border.width: 2
        border.color: dial.foreground
        antialiasing: true
    }

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        visible: !dial.pose.paused
        ShapePath {
            strokeWidth: 1.4
            strokeColor: dial.foreground
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            startX: 9; startY: 5.6
            PathLine { x: 9; y: 9 }
            PathLine { x: 11.5; y: 10.3 }
        }
    }

    Row {
        anchors.centerIn: parent
        visible: dial.pose.paused
        spacing: 2
        Rectangle { width: 2; height: 6; radius: 1; color: dial.foreground }
        Rectangle { width: 2; height: 6; radius: 1; color: dial.foreground }
    }
}
