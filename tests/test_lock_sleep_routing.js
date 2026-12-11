// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/LockRouter.qml"), "utf8");
const binding = source.match(/readonly property string lockState: ([^\n]+\n[^\n]+)\n/)[1];
const method = source.match(/    function lockForSleep\(\) \{[\s\S]*?\n    \}/)[0];
const readState = new Function("scope", "with (scope) { return " + binding + "; }");
const lockForSleep = new Function("scope", "with (scope) { " + method + "; return lockForSleep(); }");

function fixture() {
    const controller = {locked: false, secure: false,
        get state() { return !this.locked ? "unlocked" : this.secure ? "secure" : "pending"; }};
    let requests = 0;
    const nativeLock = {controller, available: true, lock() { requests++; controller.locked = true; }};
    const scope = {nativeLock, controller, nativeEffective: true,
        get lockState() { return readState(this); }};
    return {scope, controller, call: () => lockForSleep(scope), requests: () => requests};
}

test("retired native provider keeps its already pending lock visible to sleep guard", () => {
    const f = fixture();
    assert.equal(f.call(), "pending");
    assert.equal(f.requests(), 1);
    f.scope.nativeEffective = false;
    assert.equal(f.scope.lockState, "pending");
    assert.equal(f.call(), "pending", "a second locker must not be invited while native lock is pending");
    assert.equal(f.requests(), 1);
    f.controller.secure = true;
    assert.equal(f.call(), "secure");
    assert.equal(f.requests(), 1);
    f.controller.locked = f.controller.secure = false;
    assert.equal(f.call(), "unavailable", "fallback is allowed only after the native lock ends");
    f.scope.nativeEffective = true;
    assert.equal(f.call(), "pending");
    assert.equal(f.requests(), 2);
});

test("unselected or missing native provider still permits the normal fallback", () => {
    const f = fixture();
    f.scope.nativeEffective = false;
    assert.equal(f.call(), "unavailable");
    assert.equal(f.requests(), 0);
    f.scope.nativeLock = f.scope.controller = null;
    assert.equal(f.call(), "unavailable");
    assert.equal(f.requests(), 0);
});

test("native lock refusal is not reported as confirmed", () => {
    const f = fixture();
    f.scope.nativeLock.lock = () => false;
    assert.equal(f.call(), "unlocked");
    assert.equal(f.scope.lockState, "unlocked");
});
