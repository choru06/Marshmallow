// SPDX-License-Identifier: MIT
import QtQuick
import "ScrollContactLogic.js" as Logic

QtObject {
    id: lock
    required property bool presentationActive
    required property bool dragging
    property var state: Logic.fresh()
    property int leaseCount: 0
    property bool leaseLocked: false
    readonly property alias count: lock.leaseCount
    readonly property alias locked: lock.leaseLocked
    onStateChanged: {
        const current = state;
        leaseCount = current.leases.length;
        if (state === current) leaseLocked = current.locked;
    }
    signal lockStarted()

    function acquire(immediate) {
        if (!presentationActive) return 0;
        const next=Logic.acquire(state);
        if (!next.token) return 0;
        state=next.state;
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
        state=next;
        if (state.locked && presentationActive && state.episode===next.episode) lockStarted();
    }
    function release(token) {
        const next=Logic.release(state,token);
        if (next===state) return;
        if (!next.leases.length) delay.stop();
        state=next;
    }
    function reset() {
        if (delay) delay.stop();
        state=Logic.clear(state);
    }
    onPresentationActiveChanged: if (!presentationActive) reset()
    onDraggingChanged: if (dragging) delay.stop()
    property Timer delay: Timer {
        interval: 160
        onTriggered: if (lock.presentationActive && !lock.dragging) lock.beginHold()
    }
}
