// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/SwipeGesture.qml"), "utf8");
const gestureSource = fs.readFileSync(path.join(__dirname, "../companion-shell/gesture.js"), "utf8");
const Gesture = new Function(gestureSource.replace(/^\.pragma library\s*/,"")
    + "\nreturn {commitDirection, releaseVisualVelocity};")();

function setup(callback, presented = true, operation = "finish") {
    const notifications = [];
    const state = {
        tracking: true, rejected: false, claimed: true, terminalRevoked: false, terminalPreparing: false,
        startTransaction: null, sampleTransaction: null,
        primaryPoint: {}, displacement: 120, speed: 700, visualSpeed: 500,
        lastMoveTime: 1000, holdDuration: 0, direction: 0,
        effectiveCommitDistance: 88, effectiveMinimumFlickDistance: 28,
        effectiveFlickVelocity: 650, holdReadyDirection: 0, pressed: false,
        presented, lostGrabCheck: {stop() {}}, update() {},
        Gesture, Date: {now: () => 1000},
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
    for (const property of ["speed", "visualSpeed"]) {
        let current = state[property];
        Object.defineProperty(state, property, {
            get() {return current;},
            set(value) {
                if (Object.is(current,value)) return;
                current=value;
                if (callback) callback(state, property);
            }
        });
    }
    // Execute production QML methods verbatim, not a reimplementation of the
    // terminal transaction. Mock only the native state/signal publication.
    for (const name of ["finish","cancel"]) {
        const start = source.indexOf("    function " + name + "(");
        const end = source.indexOf("\n    }", start) + 6;
        const method = source.slice(start, end).trim();
        state[name] = new Function("state", "with(state) { return ("+method+"); }")(state);
    }
    state.canPresent = () => state.presented;
    if (operation === "release-decay") {
        state.Date.now = () => 1062; // midpoint of the real decay curve
        state.finish(state.primaryPoint, {});
    } else if (operation === "stale-speed") {
        state.Date.now = () => 2000;
        state.finish(state.primaryPoint, {});
    } else if (operation === "cancel") {
        state.cancel();
    } else {
        state.finish(state.primaryPoint, {});
    }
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

for (const [operation,property] of [["release-decay","visualSpeed"],["stale-speed","speed"],["cancel","visualSpeed"]]) {
    test(operation + ": velocity publication reentry emits one terminal notification", () => {
        let reentered=false;
        const {state, notifications}=setup((s,p)=>{
            if(p===property && !reentered) {
                reentered=true;
                s.presented=false;
                s.cancel();
                s.presented=true;
            }
        },true,operation);
        assert.equal(reentered,true,operation);
        assert.deepEqual(notifications,[["cancel",0,0]],operation);
        assert.equal(state.finishing,false);
        assert.equal(state.tracking,false);
        assert.equal(state.terminalPreparing,false);
        assert.equal(state.displacement,0);
    });
}
test("release decay is available on active=false and emits one commit", () => {
    let observed;
    const {notifications}=setup((s,p)=>{
        if(p==="finishing") observed=s.visualSpeed;
    },true,"release-decay");
    assert.equal(observed,250);
    assert.deepEqual(notifications,[["commit",1,250]]);
});
