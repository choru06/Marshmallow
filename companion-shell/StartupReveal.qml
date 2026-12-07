// SPDX-License-Identifier: MIT
import QtQuick

// Input is never blocked. All three startup poses use the shared recipe.
// Late outputs see the final state; accessibility and input settle immediately.
QtObject {
    id: reveal
    required property var theme
    property bool finished: false
    property bool initialized: false
    property int stage: 0
    readonly property bool enabled: style.spatial
    readonly property real bar: opacityFor(barPose)
    readonly property real dock: opacityFor(dockPose)
    readonly property real widgets: opacityFor(widgetsPose)
    readonly property real barScale: scaleFor(barPose)
    readonly property real dockScale: scaleFor(dockPose)
    readonly property real widgetsScale: scaleFor(widgetsPose)
    readonly property real barY: finished || !enabled ? 0 : barPose.poseY
    readonly property real dockY: finished || !enabled ? 0 : dockPose.poseY
    readonly property real widgetsY: finished || !enabled ? 0 : widgetsPose.poseY
    function opacityFor(pose) {
        return finished || !enabled || !style.fade ? 1 : 0.65 + 0.35 * Math.max(0, Math.min(1, pose.fadeAmount));
    }
    function scaleFor(pose) {
        return finished || !enabled ? 1 : Math.max(0.9, Math.min(1.04, pose.poseScale));
    }
    function finish() {
        finished = true;
        stage = 3;
        tick.stop();
        deadline.stop();
        completion.stop();
        barPose.settle();
        dockPose.settle();
        widgetsPose.settle();
    }
    onEnabledChanged: if (!enabled && tick && deadline && completion && barPose && dockPose && widgetsPose) finish()
    Component.onCompleted: {
        initialized = true;
        if (!enabled) finish();
        else { tick.start(); deadline.start(); }
    }
    readonly property MotionStyle style: MotionStyle {
        theme: reveal.theme
        channel: "sheet"
        // If the recipe changes mid-startup, settle the entire sequence
        // together rather than letting stagger timers replay old poses.
        onSignatureChanged: if (reveal.initialized && !reveal.finished) reveal.finish()
    }
    readonly property MotionTransition barPose: MotionTransition {
        style: reveal.style
        shown: reveal.finished || reveal.stage >= 1
        animateOnCompleted: false
        entryX: 0
        exitX: 0
        entryY: -Math.min(12, style.travel)
        exitY: entryY
        exitScale: style.entryScale
    }
    readonly property MotionTransition dockPose: MotionTransition {
        style: reveal.style
        shown: reveal.finished || reveal.stage >= 2
        animateOnCompleted: false
        entryX: 0
        exitX: 0
        entryY: Math.min(12, style.travel)
        exitY: entryY
        exitScale: style.entryScale
    }
    readonly property MotionTransition widgetsPose: MotionTransition {
        style: reveal.style
        shown: reveal.finished || reveal.stage >= 3
        animateOnCompleted: false
        entryX: 0
        exitX: 0
        entryY: Math.min(12, style.travel)
        exitY: entryY
        exitScale: style.entryScale
    }
    readonly property Timer tick: Timer {
        interval: Math.max(1, Math.round(reveal.style.duration("enter") / 2))
        repeat: true
        onTriggered: {
            ++reveal.stage;
            if (reveal.stage >= 3) {
                stop();
                reveal.completion.start();
            }
        }
    }
    readonly property Timer completion: Timer {
        interval: Math.max(1, reveal.style.duration("enter"), reveal.style.duration("fade"))
        onTriggered: reveal.finish()
    }
    readonly property Timer deadline: Timer {
        interval: Math.max(1200, 3 * reveal.tick.interval + reveal.completion.interval + 100)
        onTriggered: reveal.finish()
    }
}
