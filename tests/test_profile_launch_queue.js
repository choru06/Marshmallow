// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/app-launch/AppLauncher.qml"), "utf8");

// Exercise the exact QML functions with a deterministic clock and the
// transport boundary replaced. Qt signal/timer integration is tested separately.
function fixture() {
    let now = 1000;
    const state = {
        queuedProfiles: [], launchToken: 0, profileBusy: false, activeProfile: null, drainingProfile: null,
        dark: false, profileQueueTimeout: 8000, Date: {now: () => now},
        Artwork: {AppIcons: {profiles: {a: "p-a", b: "p-b", c: "p-c", A: "p-A"}}},
        profileTransport: {item: {available: true, run(token, payload) {
            state.started.push(payload.appId);
            return state.accept;
        }}},
        Qt: {callLater() {}}, DesktopEntry: function () {},
        started: [], failed: [], uncertain: [], handedOff: [], accept: true,
        launchFailed(id) { state.failed.push(id); },
        launchOutcomeUnknown(id) { state.uncertain.push(id); },
        profileLaunchAccepted(id) { state.handedOff.push(id); },
        setNow(value) { now = value; }
    };
    const names = ["launch", "flushProfiles", "hasPendingProfile", "expireQueuedProfiles", "completeProfile", "transportAvailable"];
    const functions = names.flatMap(name => {
        const start = source.indexOf("    function " + name + "(");
        if (start < 0) return [];
        const end = source.indexOf("\n    }", start);
        assert.ok(end > start, name);
        return [source.slice(start, end + 6).replace(/: (var|bool|string|void)(?=[,)\s])/g, "")];
    });
    const api = new Function("state", "with (state) {\n" + functions.join("\n")
        + "\nreturn {launch,flushProfiles,completeProfile: typeof completeProfile === \"function\" ? completeProfile : undefined,transportAvailable: typeof transportAvailable === \"function\" ? transportAvailable : undefined}; }")(state);
    return {state, ...api, click(id) { api.launch({id}, false, ""); },
        complete() { state.activeProfile = null; state.profileBusy = false; api.flushProfiles(); }};
}

test("same desktop ID cannot queue another launch while active or waiting", () => {
    const f = fixture();
    f.click("a"); f.click("a"); f.click("b"); f.click("b");
    assert.deepEqual(f.state.started, ["p-a"]);
    assert.deepEqual(f.state.queuedProfiles.map(r => r.appId), ["b"]);
    assert.deepEqual(f.state.failed, []);
    f.complete();
    assert.deepEqual(f.state.started, ["p-a", "p-b"]);
    f.complete();
    f.click("a");
    assert.deepEqual(f.state.started, ["p-a", "p-b", "p-a"]);
});

test("expired queued launch is reported and never dispatched", () => {
    const f = fixture();
    f.state.profileTransport.item.available = false;
    f.click("b");
    f.state.setNow(9000);
    f.state.profileTransport.item.available = true;
    f.flushProfiles();
    assert.deepEqual(f.state.started, []);
    assert.deepEqual(f.state.failed, ["b"]);
    assert.deepEqual(f.state.queuedProfiles, []);
    f.click("b");
    assert.deepEqual(f.state.started, ["p-b"]);
});

test("expiry keeps a fresh unrelated request and never cancels an active launch", () => {
    const f = fixture();
    f.click("a"); f.click("b");
    f.state.setNow(8500);
    f.click("c");
    f.state.setNow(9000);
    f.flushProfiles();
    assert.deepEqual(f.state.failed, ["b"]);
    assert.equal(f.state.activeProfile.appId, "a");
    f.complete();
    assert.deepEqual(f.state.started, ["p-a", "p-c"]);
    assert.deepEqual(f.state.queuedProfiles, []);
});

test("case-distinct desktop IDs remain separate and queue order is preserved", () => {
    const f = fixture();
    f.click("a"); f.click("A"); f.click("b");
    f.complete(); f.complete();
    assert.deepEqual(f.state.started, ["p-a", "p-A", "p-b"]);
});

test("transport refusal releases the pending ID for a deliberate retry", () => {
    const f = fixture();
    f.state.accept = false;
    f.click("a");
    assert.deepEqual(f.state.failed, ["a"]);
    assert.equal(f.state.activeProfile, null);
    f.state.accept = true;
    f.click("a");
    assert.deepEqual(f.state.started, ["p-a", "p-a"]);
    assert.equal(f.state.activeProfile.appId, "a");
});

test("a backwards clock jump cannot dispatch an indefinitely delayed click", () => {
    const f = fixture();
    f.state.profileTransport.item.available = false;
    f.click("a");
    f.state.setNow(500);
    f.state.profileTransport.item.available = true;
    f.flushProfiles();
    assert.deepEqual(f.state.started, []);
    assert.deepEqual(f.state.failed, ["a"]);
});

test("unconfirmed launch blocks another request for that app until the helper drains", () => {
    const f = fixture();
    f.click("a");
    f.state.profileTransport.item.available = false;
    // The old handler clears activeProfile on any result, even a timeout.
    if (f.completeProfile) f.completeProfile(1, {ok:false, outcomeUnknown:true});
    else f.complete();
    f.click("a");
    f.click("b");
    assert.deepEqual(f.state.queuedProfiles.map(r => r.appId), ["b"]);
    assert.deepEqual(f.state.uncertain, ["a"]);
    assert.deepEqual(f.state.failed, []);
    f.state.profileTransport.item.available = true;
    f.transportAvailable();
    f.flushProfiles();
    assert.deepEqual(f.state.started, ["p-a", "p-b"]);
    f.completeProfile(2, {ok:true});
    assert.deepEqual(f.state.handedOff, ["b"]);
    f.click("a");
    assert.deepEqual(f.state.started, ["p-a", "p-b", "p-a"]);
});

test("a confirmed failure is distinct from an unknown result and permits a new request", () => {
    const f = fixture();
    f.click("a");
    f.state.profileTransport.item.available = false;
    if (f.completeProfile) f.completeProfile(1, {ok:false, message:"not launched"});
    else f.complete();
    assert.deepEqual(f.state.failed, ["a"]);
    assert.deepEqual(f.state.uncertain, []);
    f.click("a");
    assert.deepEqual(f.state.queuedProfiles.map(r => r.appId), ["a"]);
});

test("a stale result cannot retire a different launch", () => {
    const f = fixture();
    f.click("a");
    if (f.completeProfile) f.completeProfile(99, {ok:false, outcomeUnknown:true});
    assert.equal(f.state.activeProfile.appId, "a");
    assert.deepEqual(f.state.uncertain, []);
    assert.deepEqual(f.state.failed, []);
});
