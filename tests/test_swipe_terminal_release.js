// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/SwipeGesture.qml"), "utf8");

function setup(callback, presented = true) {
    const notifications = [];
    const state = {
        tracking: true, rejected: false, claimed: true, terminalRevoked: false,
        primaryPoint: {}, displacement: 120, speed: 700, visualSpeed: 500,
        lastMoveTime: Date.now(), holdDuration: 0, direction: 0,
        effectiveCommitDistance: 88, effectiveMinimumFlickDistance: 28,
        effectiveFlickVelocity: 650, holdReadyDirection: 0, pressed: false,
        presented, lostGrabCheck: {stop() {}}, update() {},
        Gesture: {commitDirection() {return 1;}, releaseVisualVelocity(v) {return v;}},
        canPresent() {return this.presented;},
        committed(direction) {notifications.push(["commit",direction,state.visualSpeed]);},
        canceled() {notifications.push(["cancel",0,state.visualSpeed]);},
        clearFeedback() {state.claimed=false;state.displacement=0;},
        retireRejectedSession() {}
    };
    let finishing = false, tracking = true;
    Object.defineProperty(state, "finishing", {
        get() {return finishing;},
        set(value) {finishing=value;if(value && callback) callback(state,"finishing");}
    });
    Object.defineProperty(state, "tracking", {
        get() {return tracking;},
        set(value) {tracking=value;if(!value && finishing && callback) callback(state,"tracking");}
    });
    // Execute production QML methods verbatim, not a reimplementation of the
    // terminal transaction. Mock only the native state/signal publication.
    for (const name of ["finish","cancel"]) {
        const start = source.indexOf("    function " + name + "(");
        const end = source.indexOf("\n    }", start) + 6;
        const method = source.slice(start, end).trim();
        state[name] = new Function("state", "with(state) { return ("+method+"); }")(state);
    }
    state.canPresent = () => state.presented;
    state.finish(state.primaryPoint, {});
    return {state, notifications};
}
test("normal release commits exactly once and preserves terminal velocity", () => {
    const {state, notifications}=setup();
    assert.deepEqual(notifications,[["commit",1,500]]);
    assert.equal(state.tracking,false);
    assert.equal(state.finishing,false);
    assert.equal(state.displacement,0);
});
test("reentrant cancellation during either published terminal property revokes even after restoration", () => {
    for (const property of ["finishing","tracking"]) {
        const {state,notifications}=setup((s,p)=>{
            if(p===property){s.presented=false;s.cancel();s.presented=true;}
        });
        assert.deepEqual(notifications,[["cancel",0,0]]);
        assert.equal(state.finishing,false);
        assert.equal(state.displacement,0);
    }
});
test("loss of presentation without notification is checked at dispatch", () => {
    const {notifications}=setup((s,p)=>{if(p==="tracking")s.presented=false;});
    assert.deepEqual(notifications,[["cancel",0,0]]);
});
