import QtQuick
import "gesture.js" as Gesture

// Put this item over a FIXED input area and move only its painted sibling.
// It observes presses passively; a DragHandler takes over only after the intended
// axis is clear. Buttons keep taps, and perpendicular Flickables keep scrolling.
// Rendering is deliberately separate: reduced motion must not disable input.
Item {
    id: swipe
    property int axis: Qt.Vertical
    // -1: up/left, +1: down/right, 0: either direction.
    property int direction: 0
    property real commitDistance: 88
    // Optional detent for down/right; zero uses the shared distance.
    property real positiveCommitDistance: 0
    property real minimumFlickDistance: 28
    property real flickVelocity: 650
    property int dragThreshold: 12
    // Only the visual filter is customizable; never the action threshold.
    property real visualSmoothing: 32
    // Action sensitivity is separate from all visual filtering.
    property real distanceSensitivity: 1
    property real flickSensitivity: 1
    property var deviceFactors: ({})
    // Keep the final session's device until the next press. Terminal handlers
    // and recorded-preview replay can therefore use the same detent.
    property string inputDevice: "mouse"
    readonly property string devicePolicyKey: JSON.stringify([
        deviceFactors.touchDistance, deviceFactors.touchFlick,
        deviceFactors.touchpadDistance, deviceFactors.touchpadFlick])
    readonly property var effectiveSensitivity: Gesture.deviceSensitivity(
        distanceSensitivity, flickSensitivity, inputDevice, deviceFactors)
    onDevicePolicyKeyChanged: if (tracking || finishing || startTransaction !== null) cancel()
    property int holdDuration: 0
    property int holdReadyDirection: 0
    readonly property int holdCandidate: holdDuration > 0 && tracking && claimed && !rejected
        && Math.abs(displacement) >= effectiveCommitDistance ? rawCandidate : 0
    readonly property bool awaitingHold: active && holdCandidate !== 0 && holdReadyDirection !== holdCandidate
    onHoldCandidateChanged: {
        holdConfirmation.stop();
        holdReadyDirection = 0;
        if (holdCandidate !== 0) holdConfirmation.restart();
    }
    onHoldDurationChanged: if (tracking || finishing || startTransaction !== null) cancel()
    // Select from the raw sample. A change in its sign is part of the same drag.
    readonly property real directionalCommitDistance: positiveCommitDistance > 0 && displacement > 0
        ? positiveCommitDistance : commitDistance
    readonly property var effectiveThresholds: Gesture.thresholds(directionalCommitDistance,
        minimumFlickDistance, flickVelocity, dragThreshold, effectiveSensitivity.distance, effectiveSensitivity.flick)
    readonly property real effectiveCommitDistance: effectiveThresholds.distance
    readonly property real effectiveMinimumFlickDistance: effectiveThresholds.minimum
    readonly property real effectiveFlickVelocity: effectiveThresholds.velocity
    onDistanceSensitivityChanged: if (tracking || finishing || startTransaction !== null) cancel()
    onFlickSensitivityChanged: if (tracking || finishing || startTransaction !== null) cancel()
    property int acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchScreen | PointerDevice.TouchPad
    readonly property bool pressed: pointer.active || extraPoint.active
    // A canceled passive grab may never deliver UngrabPassive. Retire a
    // rejected sequence on loss of the final observer, not on a future press.
    onPressedChanged: retireRejectedSession()
    readonly property bool active: drag.active && claimed && !finishing && !rejected
    readonly property bool dragging: active
    readonly property real translation: claimed || finishing ? displacement : 0
    readonly property real progress: Math.min(1, Math.abs(translation) / effectiveCommitDistance)
    readonly property real velocity: claimed || finishing ? speed : 0
    // Visual velocity is filtered separately; commit thresholds still use the raw sample.
    readonly property real visualVelocity: claimed || finishing ? visualSpeed : 0
    // Predict the action if released now, not just the distance detent.
    // A one-shot timer expires flick momentum while a finger is held still.
    property bool velocityFresh: false
    readonly property int rawCandidate: Gesture.commitDirection(displacement,
        velocityFresh ? speed : 0, direction, effectiveCommitDistance,
        effectiveMinimumFlickDistance, effectiveFlickVelocity)
    readonly property int releaseCandidate: active && (holdDuration <= 0 || holdReadyDirection === rawCandidate)
        ? rawCandidate : 0

    // These signals run with active=false and the final translation/progress/
    // velocity still available. The feedback resets AFTER synchronous handlers
    // finish, so a consumer can capture it before animating out or snapping back.
    signal committed(int direction)
    signal canceled()

    property bool tracking: false
    property bool acceptedIntent: false
    property bool rejected: false
    property bool claimed: false
    property bool finishing: false
    // Guard final velocity publication without ending the visual drag yet.
    property bool terminalPreparing: false
    // An opening contact is already subject to policy retirement, even
    // before tracking=true has been published.
    property var startTransaction: null
    property var sampleTransaction: null
    property bool terminalRevoked: false
    property var primaryPoint: null
    property point origin: Qt.point(0, 0)
    property real displacement: 0
    property real speed: 0
    property real visualSpeed: 0
    property real lastPosition: 0
    property double lastMoveTime: 0
    readonly property var hostWindow: Window.window
    onHostWindowChanged: if (tracking || finishing || startTransaction !== null) cancel()
    function canPresent() {
        return visible && enabled && (!Window.window
            || (Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized));
    }

    function clearFeedback() {
        flickFreshness.stop();
        holdConfirmation.stop();
        holdReadyDirection = 0;
        velocityFresh = false;
        claimed = false;
        acceptedIntent = false;
        displacement = 0;
        speed = 0;
        visualSpeed = 0;
        lastPosition = 0;
        lastMoveTime = 0;
    }
    function begin(handler, point) {
        // Qt does not promise which sibling PointHandler gets the first finger.
        // Elect its observer instead of treating one particular handler as extra.
        if (!canPresent() || finishing || terminalPreparing || startTransaction !== null
                || tracking || rejected || (pointer.active && extraPoint.active)) {
            cancel();
            return;
        }
        const transaction = {revoked:false};
        startTransaction = transaction;
        try {
            if (transaction.revoked) return;
            lostGrabCheck.stop();
            clearFeedback();
            if (transaction.revoked) return;
            inputDevice = point.device.type === PointerDevice.TouchScreen ? "touch"
                : point.device.type === PointerDevice.TouchPad ? "touchpad" : "mouse";
            if (transaction.revoked) return;
            primaryPoint = handler;
            if (transaction.revoked) return;
            origin = point.scenePosition;
            if (transaction.revoked) return;
            lastMoveTime = Date.now();
            if (transaction.revoked) return;
            if (!canPresent()) { cancel(); return; }
            tracking = true;
            // Do not clear rejected here: a trackingChanged observer may
            // already have cancelled this very contact.
        } finally {
            startTransaction = null;
        }
    }
    function observe(handler, point) {
        if (handler === primaryPoint) update(point);
    }
    function ownsSample(sample) {
        return sampleTransaction === sample && !sample.revoked
            && tracking && !rejected && !finishing && !terminalPreparing;
    }
    function update(point) {
        if (!tracking || rejected || finishing || terminalPreparing) return;
        const sample = {revoked:false};
        sampleTransaction = sample;
        try {
            if (!ownsSample(sample)) return;
            const dx = point.scenePosition.x - origin.x;
            const dy = point.scenePosition.y - origin.y;
            if (!Number.isFinite(dx) || !Number.isFinite(dy)) { cancel(); return; }
            const primary = axis === Qt.Horizontal ? dx : dy;
            const cross = axis === Qt.Horizontal ? dy : dx;
            if (!acceptedIntent) {
                const result = Gesture.intent(primary, cross, direction, dragThreshold);
                if (result < 0) { cancel(); return; }
                acceptedIntent = result > 0;
                // Claiming the drag can synchronously deliver a newer sample.
                if (!ownsSample(sample)) return;
            }
            if (primary !== lastPosition) {
                const now = Date.now();
                const elapsed = now - lastMoveTime;
                const delta = primary - lastPosition;
                // Long pauses and a clock adjustment must not leave a stale fling.
                speed = Gesture.actionVelocitySample(speed, delta, elapsed);
                if (!ownsSample(sample)) return;
                visualSpeed = Gesture.visualVelocitySample(visualSpeed, delta, elapsed, visualSmoothing);
                if (!ownsSample(sample)) return;
                lastPosition = primary;
                if (!ownsSample(sample)) return;
                lastMoveTime = now;
                if (!ownsSample(sample)) return;
                velocityFresh = true;
                if (!ownsSample(sample)) return;
                flickFreshness.restart();
                if (!ownsSample(sample)) return;
            }
            displacement = primary;
        } finally {
            if (sampleTransaction === sample) sampleTransaction = null;
        }
    }
    function finish(handler, point) {
        if (!tracking || finishing || terminalPreparing || handler !== primaryPoint) return;
        lostGrabCheck.stop();
        if (rejected) {
            // Keep other still-held contacts quarantined. The final passive
            // observer going inactive retires this sequence even if Qt cancels.
            retireRejectedSession();
            return;
        }
        // eventPoint is still valid here even though handlerPoint has reset.
        update(point);
        // An invalid final sample may have canceled the sequence synchronously.
        if (!tracking || rejected) return;
        if (!canPresent()) { cancel(); return; }
        const hadGrab = claimed && !rejected;
        const age = Date.now() - lastMoveTime;
        const finalSpeed = age < 0 || age > 100 ? 0 : speed;
        const finalVisualSpeed = Gesture.releaseVisualVelocity(visualSpeed, age);
        const rawResult = hadGrab ? Gesture.commitDirection(displacement, finalSpeed, direction,
            effectiveCommitDistance, effectiveMinimumFlickDistance, effectiveFlickVelocity) : 0;
        const result = holdDuration <= 0 || (holdReadyDirection === rawResult
            && Math.abs(displacement) >= effectiveCommitDistance) ? rawResult : 0;
        terminalRevoked = false;
        // Velocity bindings also notify synchronously. Protect this phase
        // before publishing either value; keep active=true until the final
        // visual momentum is available to the existing release consumers.
        terminalPreparing = true;
        speed = finalSpeed;
        visualSpeed = finalVisualSpeed;
        finishing = true;
        terminalPreparing = false;
        tracking = false;
        if (hadGrab) {
            // Publishing active=false/tracking=false may synchronously hide,
            // resize or change the input policy, even if it is restored in
            // the same turn. Such a contact has no authorization left.
            if (!terminalRevoked && canPresent() && result !== 0) committed(result);
            else {
                if (terminalRevoked || !canPresent()) visualSpeed = 0;
                canceled();
            }
        }
        clearFeedback();
        finishing = false;
        primaryPoint = null;
        rejected = false;
    }
    function retireRejectedSession() {
        if (finishing || pressed || !rejected) return;
        tracking = false;
        primaryPoint = null;
        rejected = false;
    }
    function cancel() {
        if (startTransaction !== null) startTransaction.revoked = true;
        if (sampleTransaction !== null) sampleTransaction.revoked = true;
        if (finishing || terminalPreparing) {
            terminalRevoked = true;
            return;
        }
        lostGrabCheck.stop();
        const hadGrab = claimed;
        // System interruption (second finger, rotation, lost grab) has no fling.
        // Guard the publication as well: a velocity observer may cancel again.
        terminalPreparing = true;
        visualSpeed = 0;
        finishing = true;
        terminalPreparing = false;
        rejected = pressed; // Reject the current press, never the next one.
        if (!pressed) {
            tracking = false;
            primaryPoint = null;
        }
        if (hadGrab) canceled();
        clearFeedback();
        finishing = false;
        retireRejectedSession();
    }
    onEnabledChanged: if (!enabled) cancel()
    onVisibleChanged: if (!visible) cancel()
    onAxisChanged: if (tracking || finishing || startTransaction !== null) cancel()
    onDirectionChanged: if (tracking || finishing || startTransaction !== null) cancel()
    // Thresholds and accepted devices are part of the active input contract.
    // A layout or accessibility change must not reinterpret a held drag.
    onCommitDistanceChanged: if (tracking || finishing || startTransaction !== null) cancel()
    onPositiveCommitDistanceChanged: if (tracking || finishing || startTransaction !== null) cancel()
    onMinimumFlickDistanceChanged: if (tracking || finishing || startTransaction !== null) cancel()
    onFlickVelocityChanged: if (tracking || finishing || startTransaction !== null) cancel()
    onDragThresholdChanged: if (tracking || finishing || startTransaction !== null) cancel()
    onAcceptedDevicesChanged: if (tracking || finishing || startTransaction !== null) cancel()
    onWidthChanged: if (tracking || finishing || startTransaction !== null) cancel()
    onHeightChanged: if (tracking || finishing || startTransaction !== null) cancel()

    // Owned by the recognizer: a destroyed delegate cannot leave a deferred
    // closure referring to its old pointer handlers or cancel the next press.
    Timer {
        id: holdConfirmation
        interval: Math.max(1, Math.min(350, swipe.holdDuration))
        onTriggered: if (swipe.holdCandidate !== 0) swipe.holdReadyDirection = swipe.holdCandidate
    }
    Timer {
        id: flickFreshness
        interval: 101
        onTriggered: swipe.velocityFresh = false
    }
    Timer {
        id: lostGrabCheck
        interval: 0
        onTriggered: if (swipe.tracking && swipe.claimed && !drag.active) swipe.cancel()
    }
    PointHandler {
        id: pointer
        target: null
        acceptedDevices: swipe.acceptedDevices
        acceptedButtons: Qt.LeftButton
        onGrabChanged: (transition, point) => {
            if (transition === PointerDevice.GrabPassive) swipe.begin(pointer, point);
            else if (transition === PointerDevice.UngrabPassive) swipe.finish(pointer, point);
            else if (transition === PointerDevice.CancelGrabPassive) swipe.cancel();
        }
        onPointChanged: if (active) swipe.observe(pointer, point)
        onCanceled: swipe.cancel()
    }
    // Two passive observers detect a second finger without taking a pinch grab.
    PointHandler {
        id: extraPoint
        target: null
        acceptedDevices: swipe.acceptedDevices
        acceptedButtons: Qt.LeftButton
        onGrabChanged: (transition, point) => {
            if (transition === PointerDevice.GrabPassive) swipe.begin(extraPoint, point);
            else if (transition === PointerDevice.UngrabPassive) swipe.finish(extraPoint, point);
            else if (transition === PointerDevice.CancelGrabPassive) swipe.cancel();
        }
        onPointChanged: if (active) swipe.observe(extraPoint, point)
        onCanceled: swipe.cancel()
    }
    DragHandler {
        id: drag
        target: null
        enabled: swipe.enabled && !swipe.rejected
        acceptedDevices: swipe.acceptedDevices
        acceptedButtons: Qt.LeftButton
        minimumPointCount: 1
        maximumPointCount: 1
        // Keep the chosen axis enabled at press time so Qt takes its passive
        // grab even on a narrow handle. Delay only the exclusive takeover until
        // intent is known; the finger may already be outside that handle then.
        dragThreshold: swipe.acceptedIntent ? swipe.dragThreshold : 32767
        xAxis.enabled: swipe.axis === Qt.Horizontal
        yAxis.enabled: swipe.axis === Qt.Vertical
        onActiveChanged: {
            if (active && swipe.tracking && !swipe.rejected) {
                lostGrabCheck.stop();
                swipe.claimed = true;
                swipe.update(centroid);
            } else if (!active && swipe.claimed && !swipe.finishing) {
                // Normal release is finalized by the passive point above. Any
                // other loss of the exclusive grab must never commit an action.
                lostGrabCheck.restart();
            }
        }
        onCanceled: swipe.cancel()
    }
    // Once a drag has claimed a finger, consume a newly arriving touch instead
    // of letting that second finger accidentally click a button underneath.
    // This handler is disabled for an ordinary first tap and cannot steal from
    // the active DragHandler or a PinchHandler.
    TapHandler {
        enabled: swipe.claimed || (swipe.rejected && swipe.pressed)
        acceptedDevices: PointerDevice.TouchScreen
        gesturePolicy: TapHandler.ReleaseWithinBounds
        grabPermissions: PointerHandler.CanTakeOverFromItems | PointerHandler.ApprovesCancellation
        onPressedChanged: if (pressed) swipe.cancel()
    }
    Connections {
        target: swipe.hostWindow
        function onActiveChanged() { if (swipe.hostWindow && !swipe.hostWindow.active) swipe.cancel(); }
        function onVisibilityChanged() { if (!swipe.canPresent()) swipe.cancel(); }
    }
}
