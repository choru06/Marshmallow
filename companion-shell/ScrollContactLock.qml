// SPDX-License-Identifier: MIT
import QtQuick
import "ScrollContactLogic.js" as Logic

QtObject {
    id: lock
    required property bool presentationActive
    required property bool dragging
    property var state: Logic.fresh()
    readonly property int count: state.leases.length
    readonly property bool locked: state.locked
    signal lockStarted()

    function acquire(immediate) {
        if (!presentationActive) return 0;
        const next=Logic.acquire(state);
        if (!next.token) return 0;
        state=next.state;
        if (locked) return next.token;
        if (immediate === true) beginHold();
        else if (!delay.running && !dragging) delay.restart();
        return next.token;
    }
    function beginHold() {
        delay.stop();
        if (!presentationActive) return;
        const next=Logic.begin(state);
        if (next===state) return;
        state=next;
        if (locked && presentationActive) lockStarted();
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
