// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const load = require("./qml_js_loader.js");
const logic = load("standalone/PolkitLogic.js");

test("identity labels prefer the full name and keep the account", () => {
    assert.equal(logic.identityLabel({displayName: "마시멜로", name: "mallow", id: 1000}), "마시멜로 (mallow)");
    assert.equal(logic.identityLabel({displayName: "root", name: "root", id: 0}), "root");
    // Quickshell 0.3.2 exposes the account name as `string`.
    assert.equal(logic.identityLabel({displayName: "", string: "mallow", id: 1000}), "mallow");
    assert.equal(logic.identityLabel({displayName: "", name: "", id: 1000}), "1000");
    assert.equal(logic.identityLabel({displayName: "wheel", name: "wheel", isGroup: true}), "wheel 그룹");
    assert.equal(logic.identityLabel(null), "");
});

test("common password prompts become the Korean label", () => {
    for (const prompt of ["Password: ", "password:", "암호:", "비밀번호：", "", null])
        assert.equal(logic.promptLabel(prompt, false), "암호");
    assert.equal(logic.promptLabel("PIN: ", true), "PIN");
    assert.equal(logic.promptLabel("", true), "응답");
});

test("a dialog is shown only for a live request to our agent", () => {
    const flow = {isCompleted: false, isCancelled: false};
    assert.equal(logic.dialogShown(true, flow), true);
    assert.equal(logic.dialogShown(false, flow), false, "another agent owns the session");
    assert.equal(logic.dialogShown(true, null), false);
    assert.equal(logic.dialogShown(true, {...flow, isCompleted: true}), false);
    assert.equal(logic.dialogShown(true, {...flow, isCancelled: true}), false);
});

test("submitting needs a requested, non-empty response and no pending check", () => {
    const flow = {isResponseRequired: true, isCompleted: false};
    assert.equal(logic.canSubmit(flow, "x", false), true);
    assert.equal(logic.canSubmit(flow, "", false), false);
    assert.equal(logic.canSubmit(flow, "x", true), false);
    assert.equal(logic.canSubmit({...flow, isResponseRequired: false}, "x", false), false);
    assert.equal(logic.canSubmit(null, "x", false), false);
});

test("a failed attempt replaces PAM's error with the retry notice", () => {
    assert.deepEqual({...logic.feedback(1, "Authentication failure", true)},
        {text: logic.FAILED_NOTICE, error: true, detail: ""});
    assert.deepEqual({...logic.feedback(0, "Swipe your finger", false)},
        {text: "Swipe your finger", error: false, detail: ""});
    assert.deepEqual({...logic.feedback(0, "  ", true)}, {text: "", error: false, detail: ""});
});

test("other identities cycle and the output in use is preferred", () => {
    const a = {id: 1}, b = {id: 2};
    assert.equal(logic.nextIdentity({identities: [a, b], selectedIdentity: a}), b);
    assert.equal(logic.nextIdentity({identities: [a, b], selectedIdentity: b}), a);
    assert.equal(logic.nextIdentity({identities: [a], selectedIdentity: a}), null);
    const screens = [{name: "eDP-1"}, {name: "DP-2"}];
    assert.equal(logic.screenFor(screens, "DP-2"), screens[1]);
    assert.equal(logic.screenFor(screens, "gone"), screens[0]);
    assert.equal(logic.screenFor([], "DP-2"), null);
});


test("live authentication stays pinned until its screen disappears", () => {
    const a = {name:"eDP-1"}, b = {name:"DP-2"}, c = {name:"DP-3"};
    assert.equal(logic.screenFor([a,b,c], "DP-3", b), b);
    assert.equal(logic.screenFor([c,b,a], "eDP-1", b), b);
    assert.equal(logic.screenFor([a,c], "DP-3", b), c);
    assert.equal(logic.screenFor([a,c], "missing", b), a);
    assert.equal(logic.screenFor([], "DP-2", b), null);
    const replacement = {name:"DP-2"};
    assert.equal(logic.screenFor([a,replacement], "DP-2", b), replacement);
    assert.equal(logic.screenFor([null,a], "missing", b), a);
    assert.equal(logic.screenFor([null], "missing", b), null);
});

test("cancelled or completed requests never accept a response", () => {
    const flow = {isResponseRequired: true, isCompleted: false, isCancelled: false};
    assert.equal(logic.canSubmit(flow, "fixture", false), true);
    assert.equal(logic.canSubmit({...flow, isCancelled: true}, "fixture", false), false);
    assert.equal(logic.canSubmit({...flow, isCompleted: true}, "fixture", false), false);
});

test("held authentication actions cannot be transferred to another prompt generation",()=>{
    const revision=logic.actionRevision(true,true,true,7);
    assert.equal(revision,7);
    const held=logic.beginAction(revision);
    assert.equal(logic.acceptsAction(held,revision),true);
    assert.equal(logic.acceptsAction(null,revision),true);
    for(const next of [8,null,9]){
        assert.equal(logic.acceptsAction(held,next),false);
        const retired=logic.observeAction(held,next);
        assert.equal(logic.acceptsAction(logic.observeAction(retired,revision),revision),false);
    }
    assert.equal(logic.acceptsAction(logic.beginAction(null),revision),false);
    for(const inputs of [[false,true,true,7],[true,false,true,7],[true,true,false,7],[true,true,true,NaN]])
        assert.equal(logic.actionRevision(...inputs),null);
});
