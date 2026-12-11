// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/PolkitPrompt.qml"), "utf8");

function fixture() {
    const userA = {}, userB = {}, sent = [];
    const makeFlow = () => ({
        selectedIdentity: userA, inputPrompt: "Password:", responseVisible: false,
        isResponseRequired: true, submit(value) { sent.push([this.selectedIdentity, this.inputPrompt, value]); },
        cancelAuthenticationRequest() { sent.push(["cancel"]); }
    });
    const s = {flow: makeFlow(), waiting: false, failures: 0, promptRevision: 0, responseGate: {retiring: 0},
        liveRequest: true, field: {text: "fixture", clear() { this.text = ""; }, enabled: true, forceActiveFocus() {}},
        Logic: {nextIdentity: flow => flow.selectedIdentity === userA ? userB : userA},
        Qt: {callLater() {}, OtherFocusReason: 0}};
    s.prompt = s;
    Object.defineProperty(s, "canSubmit", {get: () => s.liveRequest && !s.waiting && s.flow.isResponseRequired && !!s.field.text});
    const names = ["clearResponse", "retireResponse", "promptChanged", "focusField", "challengeCurrent", "submit", "cancel", "chooseNextIdentity", "resetFlow", "authenticationFailed"].filter(n => source.includes("    function " + n + "("));
    const functions = names.map(n => {
        const i = source.indexOf("    function " + n + "(");
        return source.slice(i, source.indexOf("\n    }", i) + 6);
    }).join("\n");
    Object.assign(s, new Function("s", "with(s){" + functions + ";return {" + names.join(",") + "}}")(s));
    return {s, userA, userB, sent, makeFlow};
}

function during(obj, key, callback) {
    let value = obj[key], armed = true;
    Object.defineProperty(obj, key, {get: () => value, set: next => {
        value = next;
        if (armed) { armed = false; callback(); }
    }});
}

test("publishing a retired prompt revision cannot submit the previous response to another challenge", () => {
    const {s, userB, sent} = fixture();
    s.flow.selectedIdentity = userB;
    s.flow.inputPrompt = "OTP:";
    during(s, "promptRevision", () => assert.equal(s.submit(), false));
    s.promptChanged();
    assert.deepEqual(sent, []);
    assert.equal(s.field.text, "");
    s.field.text = "new-fixture";
    assert.equal(s.submit(), true);
    assert.deepEqual(sent, [[userB, "OTP:", "new-fixture"]]);
});

test("a revision observer cannot cancel or switch the incoming authentication request", () => {
    const {s, userB, sent} = fixture();
    s.flow.selectedIdentity = userB;
    during(s, "promptRevision", () => {
        s.cancel();
        assert.equal(s.chooseNextIdentity(), false);
    });
    s.retireResponse();
    assert.deepEqual(sent, []);
    assert.equal(s.flow.selectedIdentity, userB);
    assert.equal(s.field.text, "");
});

test("nested retirement keeps the outer publication guarded until clear completes", () => {
    const {s, sent} = fixture();
    during(s, "promptRevision", () => {
        s.retireResponse();
        s.field.text = "fixture";
        assert.equal(s.submit(), false);
    });
    s.retireResponse();
    assert.deepEqual(sent, []);
    assert.equal(s.field.text, "");
    s.field.text = "fresh";
    assert.equal(s.submit(), true);
});

test("a replacement flow clears the old response before exposing reset state", () => {
    const {s, makeFlow, sent} = fixture();
    s.flow = makeFlow();
    s.failures = 1;
    during(s, "failures", () => assert.equal(s.submit(), false));
    if (s.resetFlow) s.resetFlow();
    else { s.failures = 0; s.waiting = false; s.retireResponse(); }
    assert.deepEqual(sent, []);
    assert.equal(s.field.text, "");
    assert.equal(s.failures, 0);
});

test("failure publication cannot resubmit a previous response", () => {
    const {s, sent} = fixture();
    during(s, "failures", () => assert.equal(s.submit(), false));
    if (s.authenticationFailed) s.authenticationFailed();
    else { s.failures++; s.waiting = false; s.retireResponse(); s.focusField(); }
    assert.deepEqual(sent, []);
    assert.equal(s.field.text, "");
    assert.equal(s.waiting, false);
    assert.equal(s.failures, 1);
});
