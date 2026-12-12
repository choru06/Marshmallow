// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes

// A cut-paper landscape. Ridges stretch to the output, the sun and the
// little orchard keep their proportions even on a rotated display.
Item {
    id: land
    objectName: "wallpaperHills"
    required property var colors
    required property real sway
    readonly property var c: colors
    readonly property real unit: Math.min(width / 900, height / 675)
    readonly property color horizon: c.blend(c.base, c.paper, c.dark ? 0.05 : 0.72)
    readonly property color sunlight: c.dark ? c.blend(c.accent, c.ink, 0.72) : c.paper
    readonly property color distant: c.blend(c.base, c.accent, c.dark ? 0.18 : 0.10)
    readonly property color meadow: c.blend(c.tint, c.accent, c.dark ? 0.18 : 0.27)
    readonly property color near: c.blend(c.base, c.accent, c.dark ? 0.04 : 0.44)

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: land.c.dark ? land.c.paper : land.c.base }
            GradientStop { position: 0.72; color: land.horizon }
        }
    }
    Item {
        id: sky
        x: land.width * 0.737
        y: land.height * 0.309
        scale: land.unit
        // The moon uses a single concave path. No mask, blur or offscreen layer.
        Shape {
            x: -120; y: -120
            width: 240; height: 240
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: -1
                fillColor: land.sunlight
                PathSvg {
                    path: land.c.dark
                        ? "M 104 53 C 78 110 133 167 187 138 C 165 207 50 207 50 119 C 50 85 73 59 104 53 Z"
                        : "M 120 38 A 82 82 0 1 1 120 202 A 82 82 0 1 1 120 38 Z"
                }
            }
        }
        Shape {
            x: -180 + land.sway * 14; y: 16
            width: 300; height: 80
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: -1
                fillColor: land.c.dark ? land.c.blend(land.c.card, land.c.tint, 0.42)
                                       : land.c.blend(land.c.card, land.c.base, 0.38)
                PathSvg {
                    path: "M 4 55 C 8 47 16 42 32 42 C 32 21 60 12 77 25 C 96 -8 151 2 155 35 C 183 26 199 47 199 55 Z M 216 55 Q 236 30 256 55 Z"
                }
            }
        }
    }

    component Ridge: Shape {
        width: 1200
        height: 675
        preferredRendererType: Shape.CurveRenderer
        transform: Scale { xScale: land.width / 1200; yScale: land.height / 675 }
    }
    Ridge {
        x: -land.sway * land.unit * 5
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 0; y1: 310; x2: 0; y2: 610
                GradientStop { position: 0; color: land.distant }
                GradientStop { position: 1; color: land.horizon }
            }
            PathSvg {
                path: "M -36 382 C 149 316 241 431 429 465 C 732 518 869 221 1236 354 L 1236 675 L -36 675 Z"
            }
        }
        ShapePath {
            strokeWidth: -1
            fillColor: land.c.blend(land.distant, land.meadow, 0.38)
            PathSvg {
                path: "M -36 470 C 105 408 237 419 426 491 C 777 632 1000 350 1236 443 L 1236 675 L -36 675 Z"
            }
        }
    }
    // Three confectionery trees, placed at the bend of the nearer ridge.
    Item {
        x: land.width * 0.205
        y: land.height * 0.746
        scale: land.unit
        Shape {
            x: -76; y: -120
            width: 160; height: 150
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: -1
                fillColor: land.c.blend(land.meadow, land.c.accent, 0.43)
                PathSvg {
                    path: "M 20 129 V 76 H 24 V 129 Z M 72 130 V 55 H 77 V 130 Z M 120 133 V 89 H 124 V 133 Z"
                }
            }
            ShapePath {
                strokeWidth: -1
                fillGradient: LinearGradient {
                    x1: 40; y1: 22; x2: 70; y2: 111
                    GradientStop { position: 0; color: land.c.blend(land.c.tint, land.c.accent, 0.29) }
                    GradientStop { position: 1; color: land.c.blend(land.c.base, land.c.accent, 0.64) }
                }
                PathSvg {
                    path: "M 0 76 C 0 35 44 35 44 76 C 44 106 0 106 0 76 Z M 46 53 C 46 -9 103 -9 103 53 C 103 94 46 94 46 53 Z M 107 89 C 107 65 137 63 137 89 C 137 109 107 109 107 89 Z"
                }
            }
        }
    }
    Ridge {
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 0; y1: 464; x2: 0; y2: 675
                GradientStop { position: 0; color: land.meadow }
                GradientStop { position: 1; color: land.c.blend(land.meadow, land.c.tint, 0.72) }
            }
            PathSvg {
                path: "M 0 568 C 291 390 468 596 732 538 C 951 482 1035 537 1200 483 V 675 H 0 Z"
            }
        }
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 535; y1: 526; x2: 548; y2: 725
                GradientStop { position: 0; color: land.c.blend(land.meadow, land.near, 0.44) }
                GradientStop { position: 1; color: land.near }
            }
            PathSvg {
                path: "M 0 552 C 300 595 308 640 550 594 S 942 681 1200 570 V 675 H 0 Z"
            }
        }
    }
}
