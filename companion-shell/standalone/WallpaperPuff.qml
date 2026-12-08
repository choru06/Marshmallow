// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes

// A softly lit, powder-dusted marshmallow. All pigments come from the
// active wallpaper palette. The owner scales this static vector geometry.
Item {
    id: puff
    width: 160
    height: 132
    Accessible.ignored: true
    required property color lightColor
    required property color middleColor
    required property color shadeColor
    required property color highlightColor
    required property color faceColor
    required property color blushColor
    required property color shadowColor
    property bool sleepy: false

    // Flattened radial contact shadow anchors the rounded volume.
    Shape {
        width: 160; height: 132
        preferredRendererType: Shape.CurveRenderer
        transform: Scale { origin.x: 80; origin.y: 116; yScale: 0.19 }
        ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: RadialGradient {
                centerX: 80; centerY: 116; centerRadius: 76
                focalX: 80; focalY: 116
                GradientStop { position: 0; color: Qt.rgba(puff.shadowColor.r, puff.shadowColor.g, puff.shadowColor.b, 0.30) }
                GradientStop { position: 0.5; color: Qt.rgba(puff.shadowColor.r, puff.shadowColor.g, puff.shadowColor.b, 0.14) }
                GradientStop { position: 1; color: Qt.rgba(puff.shadowColor.r, puff.shadowColor.g, puff.shadowColor.b, 0) }
            }
            PathAngleArc { centerX: 80; centerY: 116; radiusX: 76; radiusY: 76; startAngle: 0; sweepAngle: 360 }
        }
    }
    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: LinearGradient {
                x1: 38; y1: 8; x2: 116; y2: 122
                GradientStop { position: 0; color: puff.lightColor }
                GradientStop { position: 0.43; color: puff.lightColor }
                GradientStop { position: 0.76; color: puff.middleColor }
                GradientStop { position: 1; color: puff.shadeColor }
            }
            startX: 12; startY: 40
            PathCubic { control1X: 12; control1Y: 18; control2X: 40; control2Y: 7; x: 80; y: 8 }
            PathCubic { control1X: 122; control1Y: 7; control2X: 148; control2Y: 20; x: 148; y: 40 }
            PathCubic { control1X: 152; control1Y: 56; control2X: 156; control2Y: 78; x: 152; y: 93 }
            PathCubic { control1X: 148; control1Y: 112; control2X: 116; control2Y: 118; x: 80; y: 118 }
            PathCubic { control1X: 43; control1Y: 118; control2X: 11; control2Y: 112; x: 8; y: 93 }
            PathCubic { control1X: 4; control1Y: 77; control2X: 8; control2Y: 55; x: 12; y: 40 }
        }
        // A broad matte crown, not a hard glass specular line.
        ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: LinearGradient {
                x1: 32; y1: 10; x2: 114; y2: 55
                GradientStop { position: 0; color: puff.highlightColor }
                GradientStop { position: 0.55; color: puff.lightColor }
                GradientStop { position: 1; color: puff.middleColor }
            }
            startX: 12; startY: 40
            PathCubic { control1X: 12; control1Y: 18; control2X: 40; control2Y: 7; x: 80; y: 8 }
            PathCubic { control1X: 122; control1Y: 7; control2X: 148; control2Y: 20; x: 148; y: 40 }
            PathCubic { control1X: 130; control1Y: 55; control2X: 30; control2Y: 58; x: 12; y: 40 }
        }
    }
    // Sparse deterministic powder marks, no per-frame random sampling.
    Repeater {
        model: [[35,28,2.2], [44,22,1.4], [55,19,2.0], [65,25,1.3],
                [74,17,1.5], [91,23,1.8], [109,27,1.2], [39,37,1.3], [58,35,1.5]]
        delegate: Rectangle {
            required property var modelData
            x: modelData[0]; y: modelData[1]
            width: modelData[2]; height: width; radius: width / 2
            color: puff.shadeColor
            opacity: 0.32
            antialiasing: true
        }
    }
    Repeater {
        model: [-1, 1]
        delegate: Item {
            id: cheek
            required property int modelData
            x: 80 + modelData * 20
            y: 69
            Rectangle {
                x: -4; y: 0
                width: 8; height: puff.sleepy ? 2.5 : 10
                radius: Math.min(width, height) / 2
                color: puff.faceColor
                antialiasing: true
            }
            Rectangle {
                x: cheek.modelData * 11 - 6; y: 13
                width: 13; height: 6; radius: 3
                color: puff.blushColor
                opacity: 0.48
                antialiasing: true
            }
        }
    }
    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: 2.3
            strokeColor: puff.faceColor
            capStyle: ShapePath.RoundCap
            fillColor: "transparent"
            startX: 75; startY: 83
            PathQuad { controlX: 80; controlY: puff.sleepy ? 85 : 91; x: 85; y: 83 }
        }
    }
}
