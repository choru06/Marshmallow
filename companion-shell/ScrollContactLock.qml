// SPDX-License-Identifier: MIT
import QtQuick
import "ScrollContactLogic.js" as Logic

QtObject {
    id: lock
    required property bool presentationActive
    required property bool dragging
    property var state: Logic.fresh()
    // The ledger is authoritative. Publish direct notification properties:
    // a derived QML binding cannot reenter itself when a consumer acquires
    // or retires a lease synchronously from countChanged/lockedChanged.
    property int count: 0
    property bool locked: false
    function publishState(next) {
        if (next === state) return;
        state = next;
        if (state !== next) return;
        // Preserve locked => count > 0 even between public notifications.
        if (!next.locked && locked) {
            locked = false;
            if (state !== next) return;
        }
        if (count !== next.leases.length) {
            count = next.leases.length;
            if (state !== next) return;
        }
        if (locked !== next.locked) locked = next.locked;
    }
    signal lockStarted()

    function acquire(immediate) {
        if (!presentationActive) return 0;
        const next=Logic.acquire(state);
        if (!next.token) return 0;
        publishState(next.state);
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
        publishState(next);
        if (state.locked && presentationActive && state.episode===next.episode) lockStarted();
    }
    function release(token) {
        const next=Logic.release(state,token);
        if (next===state) return;
        if (!next.leases.length) delay.stop();
        publishState(next);
    }
    function reset() {
        if (delay) delay.stop();
        publishState(Logic.clear(state));
    }
    onPresentationActiveChanged: if (!presentationActive) reset()
    onDraggingChanged: if (dragging) delay.stop()
    property Timer delay: Timer {
        interval: 160
        onTriggered: if (lock.presentationActive && !lock.dragging) lock.beginHold()
    }
}
