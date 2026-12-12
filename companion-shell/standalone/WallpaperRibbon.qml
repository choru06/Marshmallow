// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes

// Folded taffy. The same curve is shared by the front edge and the
// underside of each fold so the highlights stay joined at any scale.
Item {
    id: taffy
    objectName: "wallpaperRibbon"
    required property var colors
    required property real sway
    readonly property var c: colors
    readonly property color milk: c.dark ? c.blend(c.accent, c.card, 0.51) : c.paper
    readonly property color satin: c.blend(c.base, c.accent, 0.26)
    readonly property color shadow: c.dark ? c.paper : c.blend(c.accent, c.ink, 0.21)

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: taffy.c.dark ? taffy.c.paper : taffy.c.tint }
            GradientStop { position: 1; color: taffy.satin }
        }
    }
    Shape {
        width: 1200; height: 675
        preferredRendererType: Shape.CurveRenderer
        transform: [
            Scale { xScale: taffy.width / 1200; yScale: taffy.height / 675 },
            Translate { y: taffy.sway * Math.min(taffy.height * 0.012, 32) }
        ]
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 552; y1: 64; x2: 893; y2: 461
                GradientStop { position: 0; color: taffy.milk }
                GradientStop { position: 0.57; color: taffy.c.base }
                GradientStop { position: 0.90; color: taffy.satin }
                GradientStop { position: 1; color: taffy.shadow }
            }
            PathSvg { path: "M 0 404 C 467 606 527 -84 945 48 C 1000 66 1078 173 1200 126 V 710 H 0 Z" }
        }
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 712; y1: 370; x2: 1060; y2: 60
                GradientStop { position: 0; color: taffy.shadow }
                GradientStop { position: 0.53; color: taffy.c.accent }
                GradientStop { position: 1; color: taffy.milk }
            }
            PathSvg { path: "M 508 710 C 387 302 1170 126 928 43 C 1031 56 1050 196 1200 102 V 710 Z" }
        }
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 733; y1: 284; x2: 785; y2: 660
                GradientStop { position: 0; color: taffy.milk }
                GradientStop { position: 0.36; color: taffy.c.tint }
                GradientStop { position: 0.82; color: taffy.satin }
                GradientStop { position: 1; color: taffy.shadow }
            }
            PathSvg { path: "M 0 592 C 244 252 293 636 689 382 C 881 259 1008 395 1200 102 V 710 H 0 Z" }
        }
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 97; y1: 578; x2: 463; y2: 337
                GradientStop { position: 0; color: taffy.shadow }
                GradientStop { position: 0.55; color: taffy.satin }
                GradientStop { position: 1; color: taffy.milk }
            }
            PathSvg { path: "M 0 576 C 276 284 246 510 487 462 C 161 553 363 673 633 710 H 0 Z" }
        }
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 491; y1: 604; x2: 738; y2: 235
                GradientStop { position: 0; color: taffy.milk }
                GradientStop { position: 0.45; color: taffy.c.base }
                GradientStop { position: 1; color: taffy.c.blend(taffy.c.accent, taffy.shadow, 0.4) }
            }
            PathSvg { path: "M 0 238 C 165 589 360 287 514 566 C 592 707 851 490 1200 436 V 710 H 0 Z" }
        }
    }
}
