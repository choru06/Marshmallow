// SPDX-License-Identifier: MIT
import QtQuick
import "ScrollContactLogic.js" as Logic

QtObject {
    id: lock
    required property bool presentationActive
    required property bool dragging
    property var state: Logic.fresh()
    // Publish directly so a synchronous reset/acquire from either signal
    // never enters the same derived binding while it is evaluating.
    property int leaseCount: 0
    property bool leaseLocked: false
    readonly property alias count: lock.leaseCount
    readonly property alias locked: lock.leaseLocked
    function publish(next) {
        if (next === state) return;
        state = next;
        if (state !== next) return;
        // Even during a synchronous notification, a locked scroll must
        // have a live contact. Release lock before publishing zero count.
        if (!next.locked) {
            leaseLocked = false;
            if (state !== next) return;
        }
        leaseCount = next.leases.length;
        if (state !== next) return;
        if (next.locked) leaseLocked = true;
    }
    signal lockStarted()

    function acquire(immediate) {
        if (!presentationActive) return 0;
        const next=Logic.acquire(state);
        if (!next.token) return 0;
        publish(next.state);
        // countChanged can synchronously hide/reopen the owner or replace
        // the contact. Never apply this acquisition to someone else's lease.
        if (!presentationActive || !state.leases.includes(next.token)) return 0;
        if (!state.locked) {
            if (immediate === true) beginHold();
            else if (!delay.running && !dragging) delay.restart();
        }
        return presentationActive && state.leases.includes(next.token) ? next.token : 0;
    }
    function beginHold() {
        delay.stop();
        if (!presentationActive) return;
        const next=Logic.begin(state);
        if (next===state) return;
        publish(next);
        if (state.locked && presentationActive && state.episode===next.episode) lockStarted();
    }
    function release(token) {
        const next=Logic.release(state,token);
        if (next===state) return;
        if (!next.leases.length) delay.stop();
        publish(next);
    }
    function reset() {
        if (delay) delay.stop();
        publish(Logic.clear(state));
    }
    onPresentationActiveChanged: if (!presentationActive) reset()
    onDraggingChanged: if (dragging) delay.stop()
    property Timer delay: Timer {
        interval: 160
        onTriggered: if (lock.presentationActive && !lock.dragging) lock.beginHold()
    }
}
