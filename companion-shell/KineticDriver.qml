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
    property int playbackMilliseconds: 0
    property var plans: []
    readonly property bool running: clock.running
    signal sampled(var values)
    // Increment on every interruption to prevent an old synchronous sampled
    // callback from starting its clock after the consumer already stopped it.
    property int generation: 0

    function sample(progress) {
        if (!plans.length) return;
        const elapsed = Math.max(0, Math.min(1, progress)) * milliseconds;
        sampled(plans.map(plan => Motion.samplePlan(plan, elapsed)));
    }
    readonly property var velocities: {
        const elapsed = Math.max(0, Math.min(1, phase)) * milliseconds;
        const rate = playbackMilliseconds > 0 ? milliseconds / playbackMilliseconds : 0;
        return plans.map(plan => Motion.samplePlanVelocity(plan, elapsed) * rate);
    }
    function currentVelocities() { return velocities.slice(); }
    function stop() {
        generation++;
        clock.stop();
        plans = [];
        milliseconds = 0;
        playbackMilliseconds = 0;
    }
    function start(nextPlans, rate) {
        stop();
        const run = generation;
        phase = 0;
        plans = nextPlans.slice();
        milliseconds = plans.reduce((largest, plan) => Math.max(largest, plan.duration), 0);
        playbackMilliseconds = Math.round(milliseconds / Motion.bounded(rate, 1, 0.1, 2));
        sample(0);
        if (generation !== run) return;
        if (milliseconds > 0) clock.start();
        else plans = [];
    }
    onPhaseChanged: sample(phase)

    property NumberAnimation clock: NumberAnimation {
        target: root
        property: "phase"
        from: 0
        to: 1
        duration: root.playbackMilliseconds
        easing.type: Easing.Linear
        onFinished: {
            const run = root.generation;
            root.sample(1);
            if (run === root.generation) root.plans = [];
        }
    }
}
