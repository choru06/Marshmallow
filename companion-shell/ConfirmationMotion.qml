// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick

// Two mutually exclusive action faces, one shared continuous transition.
// Unlike an ordinary surface entry, the effect is a complementary 0..1
// crossfade, not the recipe's partially transparent entry/exit anchors.
MotionTransition {
    id: confirmation
    visible: false
    animateOnCompleted: false
    entryFade: 0
    exitFade: 0
    entryX: 0
    exitX: 0
    entryY: 0
    exitY: 0
    entryScale: 1
    exitScale: 1

    readonly property real progress: style.spatial ? Math.max(0, Math.min(1, reveal)) : shown ? 1 : 0
    readonly property real effect: style.fade ? Math.max(0, Math.min(1, fadeAmount)) : shown ? 1 : 0
    readonly property bool normalVisible: !shown || progress < 1 || effect < 1
    readonly property bool confirmationVisible: shown || progress > 0 || effect > 0
    readonly property bool clipping: running || (progress > 0 && progress < 1) || (effect > 0 && effect < 1)
}
