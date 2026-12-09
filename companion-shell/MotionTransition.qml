pragma ComponentBehavior: Bound
import QtQuick
import "motion.js" as Motion

// A finite pose transition. Coordinates are animated independently so changing
// direction never reinterprets a partially completed reveal on another axis.
Item {
    id: transition
    required property var style
    property bool shown: true
    // The real shell animates on creation; the laboratory starts at rest.
    property bool animateOnCompleted: true
    // Hidden hosts may update their logical destination without animating.
    property bool presentationActive: true
    onPresentationActiveChanged: if (initialized && !presentationActive) {
        trackingSuppressed = tracking;
        settle();
    }
    property bool tracking: false
    // Retire the old contact without writing the owner's tracking binding.
    property bool trackingSuppressed: false
    readonly property bool trackingActive: tracking && !trackingSuppressed && presentationActive
    property real trackProgress: 0
    // Progress velocity is in reveal units per second, not pixels.
    property real trackVelocity: 0
    property real releaseVelocity: 0
    property real anchorX: 0
    property real anchorY: 0
    property real anchorScale: 1
    property real anchorRotation: 0
    property real anchorReveal: 0
    property real anchorFade: 0
    property bool releasePending: false
    property real entryX: style.entryX
    property real entryY: style.entryY
    property real exitX: style.exitX
    property real exitY: style.exitY
    property real entryScale: style.entryScale
    property real exitScale: style.exitScale
    property real poseX: 0
    property real poseY: 0
    property real poseScale: 1
    property real entryRotation: 0
    property real poseRotation: 0
    property real entryFade: style.entryOpacity
    property real exitFade: style.exitOpacity
    property real fadeAmount: 1
    property real reveal: 1
    property bool initialized: false
    property bool restingClosed: false
    // The ordinary Qt easing remains authoritative until interrupted.
    // A linear sibling in the same finite animation group supplies its
    // normalized time; snapshots prevent changed targets from altering
    // the outgoing derivative.
    property real ordinaryPhase: 0
    property int ordinaryDuration: 0
    property var ordinaryFrom: []
    property var ordinaryTo: []
    property var ordinaryCurve: []
    property var ordinaryCurves: []
    property bool measurePaintVelocity: false
    readonly property var paintVelocity: !presentationActive || trackingSuppressed || !measurePaintVelocity || !style.spatial ? [0,0]
        : trackingActive ? [-anchorX*trackVelocity,-anchorY*trackVelocity]
        : kineticMovement.running ? [kineticMovement.velocities[1] || 0,kineticMovement.velocities[2] || 0]
        : movement.running && ordinaryDuration>0 ? [ordinaryAxisVelocity(1),ordinaryAxisVelocity(2)] : [0,0]
    function ordinaryAxisVelocity(i) {
        return (ordinaryTo[i]-ordinaryFrom[i])*Motion.splineSlope(ordinaryCurves[i]||ordinaryCurve,ordinaryPhase)*1000/ordinaryDuration;
    }

    function ordinaryVelocities() {
        if (!movement.running || ordinaryDuration <= 0) return [0, 0, 0, 0, 0];
        return ordinaryFrom.map((from, i) => (ordinaryTo[i] - from)
            * Motion.splineSlope(ordinaryCurves[i] || ordinaryCurve, ordinaryPhase) * 1000 / ordinaryDuration);
    }
    // A terminal input signal and its deferred release form one presentation.
    // Keep the surface alive between the two, including a cancelled dock reveal.
    // Replacing clocks is a synchronous handoff, not a terminal state.
    // Visibility consumers must not see a false running pulse before the
    // replacement starts or the exact settled pose is published.
    property bool retainingPresentation: false
    readonly property bool running: retainingPresentation || releasePending || movement.running || kineticMovement.running || fade.running
    readonly property bool kineticActive: kineticMovement.running
    // Native Popup lifecycle uses the actual retarget duration, not just a recipe estimate.
    readonly property int plannedDuration: Math.max(movement.running ? progressAnimation.duration : 0,
        kineticMovement.running ? kineticMovement.playbackMilliseconds : 0, fade.running ? fade.duration : 0)

    function stop() {
        if (movement && typeof movement.stop === "function") movement.stop();
        if (kineticMovement && typeof kineticMovement.stop === "function") kineticMovement.stop();
        if (fade && typeof fade.stop === "function") fade.stop();
    }
    function captureAnchor(fresh) {
        anchorX = fresh ? entryX : poseX;
        anchorY = fresh ? entryY : poseY;
        anchorScale = fresh ? entryScale : poseScale;
        anchorRotation = fresh ? entryRotation : poseRotation;
        anchorReveal = fresh ? 0 : Math.max(0, Math.min(1, reveal));
        anchorFade = fresh ? entryFade : Math.max(0, Math.min(1, fadeAmount));
    }
    function follow() {
        restingClosed = false;
        const progress = Math.max(0, Math.min(1, trackProgress));
        reveal = anchorReveal + (1 - anchorReveal) * progress;
        poseX = anchorX * (1 - progress);
        poseY = anchorY * (1 - progress);
        poseScale = 1 + (anchorScale - 1) * (1 - progress);
        poseRotation = anchorRotation * (1-progress);
        fadeAmount = style.fade ? anchorFade + (1 - anchorFade) * progress : 1;
    }
    function retainPresentation() {
        if (!running || retainingPresentation) return false;
        retainingPresentation = true;
        return true;
    }
    function settle() {
        const retained = retainPresentation();
        try {
            settlePose();
        } finally {
            if (retained) retainingPresentation = false;
        }
    }
    function settlePose() {
        stop();
        releaseTurn.stop();
        releasePending = false;
        releaseVelocity = 0;
        if (trackingActive && presentationActive && !trackingSuppressed) {
            captureAnchor(true);
            follow();
            return;
        }
        reveal = shown ? 1 : 0;
        poseX = shown ? 0 : exitX;
        poseY = shown ? 0 : exitY;
        poseScale = shown ? 1 : exitScale;
        poseRotation = 0;
        fadeAmount = shown || !style.fade ? 1 : exitFade;
        restingClosed = !shown;
    }
    function moveToTarget(restartEntry) {
        if (!initialized) return;
        if (!presentationActive || trackingSuppressed) { settle(); return; }
        if (trackingActive) { follow(); return; }
        const retained = retainPresentation();
        try {
            retarget(restartEntry);
        } finally {
            if (retained) retainingPresentation = false;
        }
    }
    function retarget(restartEntry) {
        let inherited = !restartEntry && !releasePending && kineticMovement.running
            ? kineticMovement.currentVelocities() : null;
        if (inherited === null && !restartEntry && !releasePending && movement.running
                && style.spatial && style.resolved.transitionMomentum > 0 && ordinaryDuration > 0) {
            const weight = style.resolved.transitionMomentum;
            const velocities = ordinaryVelocities().map(value => value * weight);
            if (velocities.some(value => Math.abs(value) > 0.000001)) inherited = velocities;
        }
        const kinetic = (releasePending || inherited !== null) && !restartEntry;
        const velocity = releaseVelocity;
        releaseTurn.stop();
        releaseVelocity = 0;
        const freshEntry = !kinetic && shown && (restartEntry === true || restingClosed);
        stop();
        if (!style.enabled || !presentationActive) { settle(); return; }
        if (freshEntry) {
            reveal = 0;
            poseX = entryX;
            poseY = entryY;
            poseScale = entryScale;
            poseRotation = entryRotation;
            fadeAmount = style.fade ? entryFade : 1;
        }
        restingClosed = false;
        // Set every target before starting. A shownChanged handler can run
        // before dependent QML bindings have updated their old role/target.
        const role = shown ? "enter" : "exit";
        if (!kinetic || !style.spatial) {
            const animations = [progressAnimation, xAnimation, yAnimation, scaleAnimation, rotationAnimation];
            const axes = ["master","x","y","scale","rotation"];
            for (let i=0; i<animations.length; i++) {
                animations[i].duration = style.duration(role);
                animations[i].easing.bezierCurve = style.transitionCurve(role, axes[i]);
            }
        }
        progressAnimation.to = shown ? 1 : 0;
        xAnimation.to = shown ? 0 : exitX;
        yAnimation.to = shown ? 0 : exitY;
        scaleAnimation.to = shown ? 1 : exitScale;
        rotationAnimation.to = 0;
        const plans = kinetic && style.spatial ? style.coupledGesturePlans(
            [reveal, poseX, poseY, poseScale, poseRotation],
            [progressAnimation.to, xAnimation.to, yAnimation.to, scaleAnimation.to, 0],
            inherited || [(1 - anchorReveal) * velocity, -anchorX * velocity, -anchorY * velocity, (1 - anchorScale) * velocity, -anchorRotation * velocity],
            role, 0, inherited !== null) : null;
        fade.to = shown ? 1 : exitFade;
        fade.duration = style.duration("fade");
        fade.easing.bezierCurve = style.fadeCurve(shown && !kinetic);
        if (plans) kineticMovement.start(plans);
        else {
            ordinaryFrom = [reveal, poseX, poseY, poseScale, poseRotation];
            ordinaryTo = [progressAnimation.to, xAnimation.to, yAnimation.to, scaleAnimation.to, 0];
            ordinaryCurve = style.bezierCurve(role).slice();
            ordinaryCurves = ["master","x","y","scale","rotation"].map(axis => style.transitionCurve(role,axis).slice());
            ordinaryDuration = style.spatial && (style.resolved.transitionMomentum > 0 || measurePaintVelocity)
                ? progressAnimation.duration : 0;
            ordinaryPhase = 0;
            ordinaryClock.duration = ordinaryDuration;
            movement.restart();
        }
        if (style.fade) fade.restart();
        else fadeAmount = 1;
        releasePending = false;
    }
    function replay() { if (shown) moveToTarget(true); }
    // A new logical destination during entry reuses the painted pose and
    // derivative. Only a resting page starts at its new entry anchor.
    function replayContinuous() { if (shown) moveToTarget(!running); }
    onShownChanged: if (!releasePending) moveToTarget(false)
    onTrackingChanged: if (initialized) {
        if (tracking && !presentationActive) {
            trackingSuppressed = true;
            settle();
        } else if (!tracking && trackingSuppressed) {
            trackingSuppressed = false;
            settle();
        } else if (tracking) {
            releasePending = false;
            releaseTurn.stop();
            captureAnchor(restingClosed);
            // Stop only when the gesture takes ownership, not on every move.
            stop();
            follow();
        } else {
            // SwipeGesture emits commit/cancel synchronously after active=false.
            // Wait one turn to resolve that final logical target exactly once.
            releaseVelocity = trackVelocity;
            releasePending = true;
            releaseTurn.restart();
        }
    }
    Timer {
        id: releaseTurn
        interval: 0
        onTriggered: if (transition.releasePending && !transition.tracking) transition.moveToTarget(false)
    }
    onTrackProgressChanged: if (initialized && presentationActive && !trackingSuppressed && trackingActive) follow()
    onRunningChanged: if (!running && !shown && !trackingActive) restingClosed = true
    Component.onCompleted: {
        initialized = true;
        trackingSuppressed = tracking && !presentationActive;
        if (shown && animateOnCompleted) moveToTarget(true);
        else settle();
    }
    Connections {
        target: transition.style
        function onSignatureChanged() { if (transition.initialized) transition.settle(); }
    }
    KineticDriver {
        id: kineticMovement
        onSampled: values => {
            transition.reveal = values[0];
            transition.poseX = values[1];
            transition.poseY = values[2];
            transition.poseScale = values[3];
            transition.poseRotation = values[4];
        }
    }
    ParallelAnimation {
        id: movement
        NumberAnimation {
            id: ordinaryClock
            target: transition; property: "ordinaryPhase"
            from: 0; to: 1
            easing.type: Easing.Linear
        }
        NumberAnimation {
            id: progressAnimation
            objectName: "motionRevealAnimation"
            target: transition; property: "reveal"
            easing.type: Easing.BezierSpline
        }
        NumberAnimation {
            id: xAnimation
            target: transition; property: "poseX"
            easing.type: Easing.BezierSpline
        }
        NumberAnimation {
            id: yAnimation
            target: transition; property: "poseY"
            easing.type: Easing.BezierSpline
        }
        NumberAnimation {
            id: scaleAnimation
            target: transition; property: "poseScale"
            easing.type: Easing.BezierSpline
        }
        NumberAnimation {
            id: rotationAnimation
            target: transition; property: "poseRotation"
            easing.type: Easing.BezierSpline
        }
    }
    NumberAnimation {
        id: fade
        target: transition; property: "fadeAmount"
        easing.type: Easing.BezierSpline
    }
}
