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
    // Publish the logical run, not the raw clock signal: Qt may announce
    // running=false before emitting finished. Consumers can start a new run
    // synchronously from either sampled or runningChanged.
    property bool driving: false
    // A direct alias forwards the storage notification without evaluating
    // a binding. A runningChanged observer may synchronously start/stop
    // another generation; never reenter the old binding evaluation.
    readonly property alias running: root.driving
    signal sampled(var values)
    property double generation: 0
    property double clockGeneration: -1
    property double terminalGeneration: -1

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
    // Every property publication can synchronously reenter start/stop. The
    // latest request owns the driver; a suspended caller may not clear it.
    function retire() {
        const run = generation + 1;
        generation = run;
        if (generation !== run) return -1;
        clock.stop();
        if (generation !== run) return -1;
        plans = [];
        if (generation !== run) return -1;
        milliseconds = 0;
        if (generation !== run) return -1;
        playbackMilliseconds = 0;
        if (generation !== run) return -1;
        driving = false;
        return generation === run ? run : -1;
    }
    function stop() { retire(); }
    function start(nextPlans, rate) {
        const run = retire();
        if (run < 0) return;
        const copy = nextPlans.slice();
        const duration = copy.reduce((largest, plan) => Math.max(largest, plan.duration), 0);
        phase = 0;
        if (generation !== run) return;
        plans = copy;
        if (generation !== run) return;
        milliseconds = duration;
        if (generation !== run) return;
        playbackMilliseconds = Math.round(duration / Motion.bounded(rate, 1, 0.1, 2));
        if (generation !== run) return;
        sample(0);
        if (generation !== run) return;
        if (duration > 0) {
            terminalGeneration = -1;
            if (generation !== run) return;
            clockGeneration = run;
            if (generation !== run) return;
            driving = true;
            if (generation === run) clock.start();
        } else plans = [];
    }
    function handlePhase() {
        if (clockGeneration !== generation) return;
        // The terminal value belongs to finished(), not two publications
        // (phase==1 and finished). Let the Qt clock retire before calling
        // a consumer that may synchronously start another clock.
        if (phase >= 1) terminalGeneration = generation;
        else sample(phase);
    }
    function finish() {
        const run = clockGeneration;
        if (run !== generation || terminalGeneration !== run || clock.running || phase < 1) return;
        terminalGeneration = -1;
        if (generation !== run) return;
        sample(1);
        if (generation !== run) return;
        plans = [];
        if (generation !== run) return;
        driving = false;
    }
    onPhaseChanged: handlePhase()

    property NumberAnimation clock: NumberAnimation {
        target: root
        property: "phase"
        from: 0
        to: 1
        duration: root.playbackMilliseconds
        easing.type: Easing.Linear
        onFinished: root.finish()
    }
}
