pragma ComponentBehavior: Bound
import QtQuick
import "motion.js" as Motion

// A single finite linear Qt animation drives one or several precomputed
// Hermite curves. No always-running timer and no mutable QEasingCurve passed
// between QML objects. Consumers own their positions and decide when to stop.
QtObject {
    id: root
    property real phase: 0
    property int milliseconds: 0
    property var plans: []
    readonly property bool running: clock.running
    signal sampled(var values)

    function sample(progress) {
        if (!plans.length) return;
        const elapsed = Math.max(0, Math.min(1, progress)) * milliseconds;
        sampled(plans.map(plan => Motion.samplePlan(plan, elapsed)));
    }
    function stop() {
        clock.stop();
        plans = [];
    }
    function start(nextPlans) {
        stop();
        phase = 0;
        plans = nextPlans;
        milliseconds = plans.reduce((largest, plan) => Math.max(largest, plan.duration), 0);
        sample(0);
        if (milliseconds > 0) clock.start();
        else sample(1);
    }
    onPhaseChanged: sample(phase)

    property NumberAnimation clock: NumberAnimation {
        target: root
        property: "phase"
        from: 0
        to: 1
        duration: root.milliseconds
        easing.type: Easing.Linear
        onFinished: root.sample(1)
    }
}
