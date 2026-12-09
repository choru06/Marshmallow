// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes
import "IslandTimerDial.js" as Geometry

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
    readonly property var arcPose: Geometry.ringPose(pose ? pose.sweep : 0)

    // All paths share the same reference coordinates, including when a host
    // allocates a different size. Keep the ring round and centered.
    Item {
        id: artwork
        objectName: "timerDialArtwork"
        anchors.centerIn: parent
        width: 18
        height: 18
        scale: Math.max(0, Math.min(dial.width / width, dial.height / height))
        visible: scale > 0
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
            objectName: "timerDialArc"
            visible: dial.arcPose.kind === "arc"
            ShapePath {
                strokeWidth: 2
                strokeColor: dial.foreground
                fillColor: "transparent"
                capStyle: ShapePath.RoundCap
                PathAngleArc {
                    centerX: 9; centerY: 9
                    radiusX: 7; radiusY: 7
                    startAngle: dial.arcPose.start
                    sweepAngle: dial.arcPose.sweep
                }
            }
        }

        // Below the diameter of a full cap, the bead grows from zero at
        // the true angular midpoint. No minimum-length fake progress.
        Rectangle {
            objectName: "timerDialBead"
            visible: dial.arcPose.kind === "bead"
            width: dial.arcPose.diameter
            height: width
            x: dial.arcPose.dotX - width/2
            y: dial.arcPose.dotY - height/2
            radius: width/2
            color: dial.foreground
            antialiasing: true
        }

        // A whole ring has no overlapping caps at the seam.
        Rectangle {
            anchors.centerIn: parent
            objectName: "timerDialFull"
            visible: dial.arcPose.kind === "full"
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
            visible: !dial.pose || !dial.pose.paused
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
            visible: !!dial.pose && dial.pose.paused
            spacing: 2
            Rectangle { width: 2; height: 6; radius: 1; color: dial.foreground }
            Rectangle { width: 2; height: 6; radius: 1; color: dial.foreground }
        }
    }
}
