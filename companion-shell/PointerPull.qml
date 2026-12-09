import QtQuick
import "design.js" as Design
import "PointerPullLogic.js" as PullLogic

// Observe the button's fixed input area while only its painted contents move.
// While the control is held it also keeps the surrounding scrolling still.
Item {
    id: pull
    required property Item control
    required property var theme
    required property bool pressed
    readonly property var hostWindow: control ? control.Window.window : null
    // Sliders already move with the finger: they only need the hold.
    property bool follows: true
    readonly property bool usable: !!control && control.enabled && control.visible
        && (!hostWindow || (hostWindow.visibility !== Window.Hidden && hostWindow.visibility !== Window.Minimized))
    // A preview may paint a button as pressed without anyone holding it.
    readonly property bool contact: pressed && !!control && control.down !== false
    // Lasts as long as the finger stays down, even after it slides off the button.
    property bool holding: false
    property bool retiredContact: false
    property var lockedViews: []
    MotionStyle { id: motion; theme: pull.theme; channel: "controls"; onSignatureChanged: if (rebound) pull.reset() }
    readonly property real limit: Math.min(6, motion.follow)
    readonly property bool available: usable && motion.spatial && limit > 0
    readonly property var boundedPose: PullLogic.boundedOffset(displacement.x * fraction, displacement.y * fraction,
        available && !suppressed ? limit : 0)
    readonly property point offset: Qt.point(boundedPose.x, boundedPose.y)
    property point displacement: Qt.point(0, 0)
    property point contactAnchor: Qt.point(0, 0)
    property real fraction: 1
    readonly property bool activeMotion: tracking || rebound.running || (pressed && (offset.x !== 0 || offset.y !== 0))
    property bool tracking: false
    property bool suppressed: false
    // Normalized contact is frozen for the duration of a painted ripple.
    // It contains no absolute coordinates and is never persisted.
    property point contactPosition: Qt.point(0.5, 0.5)

    function hold() {
        if (holding || retiredContact) return;
        holding = true;
        // Every scrolling ancestor holds still, so an outer sheet cannot take
        // the drag from a control inside a nested list.
        for (let node = control.parent; node && holding; node = node.parent) {
            if (typeof node.acquireScrollLock !== "function") continue;
            // Keep the exact lease with its original scrolling ancestor.
            const token = node.acquireScrollLock(!follows);
            if (!token) continue;
            if (!holding) { node.releaseScrollLock(token); break; }
            lockedViews = lockedViews.concat([{view:node,token:token}]);
        }
        if (!holding) return;
        if (typeof control.focusPolicy === "number" && control.focusPolicy !== Qt.NoFocus && !control.activeFocus)
            control.forceActiveFocus(Qt.MouseFocusReason);
    }
    function unhold() {
        if (!holding) return;
        holding = false;
        const views = lockedViews;
        lockedViews = [];
        for (const lease of views)
            if (lease.view && typeof lease.view.releaseScrollLock === "function")
                lease.view.releaseScrollLock(lease.token);
    }
    function retireContact() {
        retiredContact = contact || (!!pointer && pointer.active);
        unhold();
        if (rebound) cancel();
    }
    function updateHold() {
        if (!usable) { retireContact(); return; }
        const next = PullLogic.holdState(retiredContact, usable, contact, !!pointer && pointer.active);
        retiredContact = next.retired;
        if (next.intent === "acquire" && (!follows || (!!pointer && pointer.active))) hold();
        else if (next.intent === "release") unhold();
    }
    onUsableChanged: updateHold()
    onContactChanged: updateHold()
    Component.onCompleted: updateHold()
    Component.onDestruction: unhold()
    function reset() {
        rebound.stop();
        if (cancelCheck) cancelCheck.stop();
        tracking = false;
        displacement = Qt.point(0, 0);
        contactAnchor = Qt.point(0, 0);
        fraction = 1;
    }
    function beginContact(localX, localY) {
        if (!usable || retiredContact) return;
        if (cancelCheck) cancelCheck.stop();
        // Snapshot the live pose before stopping its animation. Repressing
        // while the old contact rebounds must not teleport the surface.
        const prior = offset;
        rebound.stop();
        contactAnchor = Qt.point(prior.x, prior.y);
        displacement = contactAnchor;
        fraction = 1;
        contactPosition = Qt.point(Math.max(0, Math.min(1, localX / Math.max(1, control.width))),
            Math.max(0, Math.min(1, localY / Math.max(1, control.height))));
        suppressed = false;
        tracking = true;
    }
    function cancel() {
        suppressed = true;
        reset();
    }
    function follow() {
        // Qt clears the point coordinates before announcing the passive ungrab.
        if (!pointer.active || !tracking || !(pressed || holding) || !available) return;
        const dx = pointer.point.scenePosition.x - pointer.point.scenePressPosition.x;
        const dy = pointer.point.scenePosition.y - pointer.point.scenePressPosition.y;
        const next = PullLogic.followOffset(contactAnchor.x, contactAnchor.y, dx, dy, limit);
        displacement = Qt.point(next.x, next.y);
    }
    function release() {
        if (!tracking) return;
        tracking = false;
        if (available && (displacement.x !== 0 || displacement.y !== 0))
            rebound.restart();
        else
            reset();
    }
    onAvailableChanged: if (!available) cancel()
    onPressedChanged: {
        if (pressed && !retiredContact) {
            suppressed = false;
            if (!pointer.active) contactPosition = Qt.point(0.5, 0.5);
            follow();
        } else if (tracking) cancelCheck.restart();
    }
    // An owned timer cannot call back into a destroyed delegate.
    Timer {
        id: cancelCheck
        interval: 0
        onTriggered: if (pull.tracking && pointer.active && !pull.pressed && !pull.holding) pull.cancel()
    }

    PointHandler {
        id: pointer
        parent: pull.control
        target: null
        enabled: pull.follows && pull.usable
        onActiveChanged: pull.updateHold()
        acceptedButtons: Qt.LeftButton
        onGrabChanged: (transition, point) => {
            if (transition === PointerDevice.GrabPassive) {
                const local = pull.control.mapFromItem(null, point.scenePosition.x, point.scenePosition.y);
                pull.beginContact(local.x, local.y);
            } else if (transition === PointerDevice.UngrabPassive) {
                pull.release();
            } else if (transition === PointerDevice.CancelGrabPassive) {
                pull.retireContact();
            }
        }
        onPointChanged: pull.follow()
        onCanceled: pull.retireContact()
    }
    Connections {
        target: pull.control
        ignoreUnknownSignals: true
        // Letting go outside the button also reports a cancel; let that rebound finish.
        function onCanceled() { if (!pointer.active) { pull.unhold(); if (!rebound.running) pull.cancel(); } }
        function onParentChanged() { if (pull.holding || pull.contact) pull.retireContact(); }
    }
    Connections {
        target: pull.hostWindow
        function onActiveChanged() {
            if (pull.hostWindow && !pull.hostWindow.active) pull.retireContact();
        }
    }
    NumberAnimation {
        id: rebound
        target: pull
        property: "fraction"
        from: 1
        to: 0
        duration: motion.duration("release")
        easing.type: motion.easing("release")
        easing.bezierCurve: motion.bezierCurve("release")
        easing.overshoot: motion.overshoot
        onFinished: pull.reset()
    }
}
