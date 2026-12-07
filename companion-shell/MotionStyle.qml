import QtQuick
import "motion.js" as Motion

// A shared recipe resolver, not an animation owner. Consumers keep pointer
// motion direct and stop their TOP-LEVEL animation groups on signature changes.
// Values are deterministic and this object creates no timers or animations.
QtObject {
    id: root
    required property var theme
    property string channel: "controls"

    // Config shares recipes across consumers; preview and third-party themes
    // retain the original resolver. Durations still respect each theme.
    readonly property var resolved: theme && typeof theme.resolveMotionProfile === "function"
        ? theme.resolveMotionProfile(channel) : Motion.resolve(theme, channel)
    readonly property bool enabled: resolved.enabled
    readonly property bool spatial: resolved.spatial
    readonly property bool ambient: resolved.ambient
    readonly property bool fade: resolved.fade
    // Distances are logical pixels; scale and stretch are dimensionless.
    readonly property real travel: resolved.travel
    readonly property real pressDepth: resolved.pressDepth
    readonly property real follow: resolved.follow
    readonly property real stretch: resolved.stretch
    readonly property real pressedScale: resolved.pressedScale
    readonly property real entryScale: resolved.entryScale
    readonly property real exitScale: resolved.exitScale
    readonly property real entryX: resolved.entryX
    readonly property real entryY: resolved.entryY
    readonly property real exitX: resolved.exitX
    readonly property real exitY: resolved.exitY
    readonly property real entryOpacity: resolved.entryOpacity
    readonly property real exitOpacity: resolved.exitOpacity
    readonly property real overshoot: resolved.overshoot
    readonly property real ambientAmplitude: resolved.ambientAmplitude
    readonly property string entryStyle: resolved.entryStyle
    readonly property string exitStyle: resolved.exitStyle

    readonly property var times: {
        const result = {};
        for (const role of Motion.roles)
            result[role] = scaledDuration(role);
        return result;
    }
    // Include resolved durations so legacy themes with a custom duration()
    // function also invalidate a running consumer when their speed changes.
    readonly property string signature: JSON.stringify([resolved, times])

    function scaledDuration(role) {
        if (!resolved.enabled || (role === "ambient" && !resolved.ambient)
                || (role === "fade" && !resolved.fade)) return 0;
        const geometryAtRest = role === "enter" ? resolved.entryX === 0 && resolved.entryY === 0 && resolved.entryScale === 1
                : role === "exit" ? resolved.exitX === 0 && resolved.exitY === 0 && resolved.exitScale === 1 : false;
        const fadeOnly = !resolved.spatial || geometryAtRest;
        if (fadeOnly && !resolved.fade) return 0;
        let milliseconds = fadeOnly ? resolved.durations.fade
                : resolved.durations[role] || resolved.durations.settle;
        // Config.duration applies the existing speed/animationScale contract.
        // Test themes and third-party themes can retain their own time mapping.
        milliseconds = theme && typeof theme.duration === "function"
                ? theme.duration(milliseconds) : milliseconds / resolved.speed;
        const maximum = resolved.reduced ? 120 : fadeOnly || role === "fade" ? 400
                : role === "ambient" ? 6000 : role === "press" ? 500 : 1600;
        return Math.round(Motion.bounded(milliseconds, 0, 0, maximum));
    }

    function duration(role) {
        return times[role] === undefined ? times.settle : times[role];
    }

    function easing(role) {
        // Assigning easing.bezierCurve in Qt changes its type to BezierSpline.
        // A single representation keeps every consumer and live curve change
        // consistent, including the exact cubic OutBack polynomial in motion.js.
        return Easing.BezierSpline;
    }

    function bezierCurve(role) {
        return (resolved.curves[role] || resolved.curves.settle).points;
    }

    function transitionCurve(role, axis) {
        return role === "enter" && resolved.transitionTracks[axis]
            ? resolved.transitionTracks[axis] : bezierCurve(role);
    }

    function fadeCurve(entering) {
        return entering && resolved.transitionTracks.opacity ? resolved.transitionTracks.opacity : bezierCurve("fade");
    }

    // Return immutable numbers, never mutate another QML animation's
    // easing value type from a pointer-handler callback.
    function dragResponse(distance, detent, anchor) {
        return Motion.anchoredDragResponse(distance, detent, resolved.gestureResistance, anchor);
    }

    function boundedDragResponse(distance, detent, anchor, lower, upper) {
        return Motion.boundedDragResponse(distance, detent, resolved.gestureResistance, anchor, lower, upper,
            resolved.gestureBoundarySoftness);
    }
    function boundaryVelocity(response, velocity) { return Motion.boundaryVelocity(response, velocity); }

    function gestureTime(from, to, velocity, role, applyFactor, referenceDistance) {
        let milliseconds = spatial ? duration(role) : 0;
        if (spatial && applyFactor !== false) {
            // The release is a spatial operation even if ordinary entry/exit
            // was configured as fade-only; geometry must not snap at release.
            const raw = resolved.durations[role] || resolved.durations.settle;
            const scaled = theme && typeof theme.duration === "function"
                ? theme.duration(raw) : raw / resolved.speed;
            milliseconds = Motion.gestureDuration(resolved, from, to, velocity, scaled, role, referenceDistance);
        }
        return milliseconds;
    }

    function boundedGesturePlan(from, to, velocity, role, lower, upper) {
        return Motion.boundedKineticPlan(resolved, from, to, velocity, gestureTime(from, to, velocity, role),
            role, lower, upper);
    }
    function gesturePlan(from, to, velocity, role, applyFactor) {
        return Motion.kineticPlan(resolved, from, to, velocity, gestureTime(from, to, velocity, role, applyFactor), role);
    }

    // A vector pose has one clock. Different coordinate deltas may have
    // different velocity tangents, but must share the same settlement time.
    function layerLag(offset, velocity, maxShift) {
        return Motion.layerLag(offset, velocity, resolved.gestureParallax, spatial, maxShift);
    }
    function gestureShape(offset, detent, velocity) {
        return Motion.gestureShape(offset, detent, resolved.gestureDeformation, spatial, velocity, resolved.gestureVelocityDeformation);
    }
    function coupledGesturePlans(from, to, velocity, role, reference, inherited) {
        let anchor = reference;
        if (!(Math.abs(to[anchor] - from[anchor]) >= 0.0001))
            anchor = from.findIndex((value, i) => Math.abs(to[i] - value) >= 0.0001);
        if (anchor < 0) anchor = from.findIndex((value, i) => to[i] !== value);
        const milliseconds = anchor < 0 ? 0 : gestureTime(from[anchor], to[anchor], velocity[anchor], role, true, anchor === 0 || anchor === 3 ? 1 : anchor === 4 ? 8 : 88);
        // The old curve derivative already includes the momentum multiplier.
        const recipe = inherited === true ? Object.assign({}, resolved, {gestureMomentum: 1}) : resolved;
        return from.map((start,i)=>{
            const axis=Motion.axisRecipe(recipe,["reveal","x","y","scale","rotation"][i]);
            return i===4 ? Motion.limitKineticPlan(Motion.kineticPlan(axis,start,to[i],velocity[i],milliseconds,role),-12,12,1)
                : Motion.kineticPlan(axis,start,to[i],velocity[i],milliseconds,role);
        });
    }

    function stagger(index) {
        if (!resolved.spatial || resolved.staggerMs <= 0) return 0;
        let milliseconds = Math.max(0, Math.min(8, Math.floor(index))) * resolved.staggerMs;
        milliseconds = theme && typeof theme.duration === "function"
                ? theme.duration(milliseconds) : milliseconds / resolved.speed;
        return Math.round(Motion.bounded(milliseconds, 0, 0, 180));
    }
}
