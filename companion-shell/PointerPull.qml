import QtQuick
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
    // Publish owner and leases together. QML observers may synchronously
    // replace a hold from holdingChanged or an ancestor's acquire/release.
    property var leaseState: ({owner:null, views:[]})
    // Direct public notification state avoids reentering a derived binding
    // from holdingChanged or lockedViewsChanged. The owner ledger stays
    // authoritative and superseded publications cannot overwrite a new hold.
    property bool leaseHeld: false
    property var leaseViews: []
    readonly property alias holding: pull.leaseHeld
    readonly property alias lockedViews: pull.leaseViews
    function publishLeaseState(next) {
        leaseState = next;
        if (leaseState !== next) return;
        if (lockedViews !== next.views) leaseViews = next.views;
        if (leaseState !== next) return;
        const held = next.owner !== null;
        if (holding !== held) leaseHeld = held;
    }
    property bool retiredContact: false
    property bool destroying: false
    // Standalone pulls and button faces use the same controls recipe. Only
    // the recipe is shared; each consumer still owns its animation writers.
    readonly property alias controlMotion: motion
    readonly property alias motionSignature: motion.signature
    MotionStyle { id: motion; theme: pull.theme; channel: "controls"; onSignatureChanged: if (rebound) pull.reset() }
    readonly property real limit: Math.min(6, motion.follow)
    readonly property bool available: usable && motion.spatial && limit > 0
    readonly property point offset: {
        if ((displacement.x === 0 && displacement.y === 0) || !available || suppressed)
            return Qt.point(0, 0);
        const bounded = PullLogic.boundedOffset(displacement.x * fraction, displacement.y * fraction, limit);
        return Qt.point(bounded.x, bounded.y);
    }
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
        if (leaseState.owner !== null || retiredContact || destroying || !usable || !control) return;
        const owner = {};
        const target = control;
        publishLeaseState({owner:owner, views:[]});
        // Every scrolling ancestor holds still, so an outer sheet cannot take
        // the drag from a control inside a nested list. A returned token may
        // belong to a hold that was retired while acquireScrollLock ran.
        if (leaseState.owner !== owner || !target) return;
        for (let node = target.parent; node && leaseState.owner === owner;) {
            const ancestor = node.parent;
            if (typeof node.acquireScrollLock !== "function") { node = ancestor; continue; }
            const token = node.acquireScrollLock(!follows);
            if (!token) { node = ancestor; continue; }
            if (leaseState.owner !== owner) {
                if (node && typeof node.releaseScrollLock === "function") node.releaseScrollLock(token);
                break;
            }
            publishLeaseState({owner:owner, views:leaseState.views.concat([{view:node,token:token}])});
            if (leaseState.owner !== owner) break;
            node = ancestor;
        }
        if (leaseState.owner !== owner || !target || control !== target) return;
        if (typeof target.focusPolicy === "number" && target.focusPolicy !== Qt.NoFocus && !target.activeFocus)
            target.forceActiveFocus(Qt.MouseFocusReason);
    }
    function unhold() {
        if (leaseState.owner === null) return;
        // Retire the old lease set before announcing holding=false. A new
        // hold started by an observer must not be cleared by this release.
        const views = leaseState.views;
        publishLeaseState({owner:null, views:[]});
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
        if (next.intent === "acquire") hold();
        else if (next.intent === "release") unhold();
    }
    onUsableChanged: updateHold()
    onContactChanged: updateHold()
    Component.onCompleted: updateHold()
    Component.onDestruction: { destroying = true; unhold(); }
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
