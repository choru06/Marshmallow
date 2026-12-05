// SPDX-License-Identifier: MIT
import QtQuick

// Input is never blocked. Late outputs see the final state; reduced motion
// and a hard deadline both snap to rest rather than waiting on animations.
QtObject {
    id: reveal
    required property var theme
    property bool finished: false
    property int stage: 0
    readonly property bool enabled: theme.animationsEnabled !== false && theme.motionEnabled !== false
        && theme.reducedMotion !== true
    readonly property real bar: finished || stage >= 1 || !enabled ? 1 : 0.65
    readonly property real dock: finished || stage >= 2 || !enabled ? 1 : 0.65
    readonly property real widgets: finished || stage >= 3 || !enabled ? 1 : 0.65
    function finish() {
        finished = true;
        stage = 3;
        tick.stop();
        deadline.stop();
    }
    onEnabledChanged: if (!enabled) finish()
    Component.onCompleted: {
        if (!enabled) finish();
        else { tick.start(); deadline.start(); }
    }
    readonly property Timer tick: Timer {
        interval: 180
        repeat: true
        onTriggered: {
            ++reveal.stage;
            if (reveal.stage >= 3) reveal.finish();
        }
    }
    readonly property Timer deadline: Timer {
        interval: 1200
        onTriggered: reveal.finish()
    }
}
