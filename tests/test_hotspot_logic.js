// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const load = require("./qml_js_loader");

const logic = load("HotspotLogic.js");
const plain = value => JSON.parse(JSON.stringify(value));

test("names are 1 to 32 UTF-8 bytes without hidden characters", () => {
    for (const name of ["Hotspot-mm", "집 핫스팟", "a", "x".repeat(32), "가".repeat(10), "😀".repeat(8)])
        assert.equal(logic.nameProblem(name), "", name);
    assert.equal(logic.nameProblem(""), "name-empty");
    assert.equal(logic.nameProblem("   "), "name-empty");
    assert.equal(logic.nameProblem(null), "name-empty");
    assert.equal(logic.nameProblem("x".repeat(33)), "name-long");
    assert.equal(logic.nameProblem("가".repeat(11)), "name-long");
    for (const name of ["tab\there", "new\nline", "bidi\u202ename", "zero\u200bwidth"])
        assert.equal(logic.nameProblem(name), "name-invalid", JSON.stringify(name));
    assert.equal(logic.utf8Length("a가😀"), 1 + 3 + 4);
});

test("passwords are 8 to 63 printable ASCII characters; empty keeps a saved one", () => {
    for (const password of ["12345678", "x".repeat(63), "with space ok", "abcd-efgh-jkmn"])
        assert.equal(logic.passwordProblem(password, false), "", password);
    assert.equal(logic.passwordProblem("", false), "password-required");
    assert.equal(logic.passwordProblem("", true), "");
    assert.equal(logic.passwordProblem("1234567", true), "password-short");
    assert.equal(logic.passwordProblem("x".repeat(64), false), "password-long");
    assert.equal(logic.passwordProblem("한글암호여덟자리", false), "password-invalid");
    assert.equal(logic.passwordProblem("tab\tinside", false), "password-invalid");
    assert.equal(logic.passwordProblem(12345678, false), "password-invalid");
    for (const code of ["name-empty", "name-long", "name-invalid", "password-required", "password-short",
                        "password-long", "password-invalid"])
        assert.notEqual(logic.problemMessage(code), "", code);
    assert.equal(logic.problemMessage("other"), "");
});

test("the start payload carries exactly the name and the password", () => {
    assert.deepEqual(JSON.parse(logic.payload("집 핫스팟", "abcd-efgh-jkmn", false)), {name: "집 핫스팟", password: "abcd-efgh-jkmn"});
    assert.deepEqual(JSON.parse(logic.payload("Hotspot", "", true)), {name: "Hotspot", password: ""});
    assert.equal(logic.payload("Hotspot", "", false), null);
    assert.equal(logic.payload("", "abcd-efgh-jkmn", false), null);
    assert.equal(logic.payload("Hotspot", "short", true), null);
});

const reply = {supported: true, reason: "", active: false, activating: false, saved: false, name: "Hotspot-mm",
    disconnects: true, current: "Home", suggestedPassword: "abcd-efgh-jkmn"};

test("status replies are checked field by field", () => {
    assert.deepEqual(plain(logic.status(reply)), reply);
    // A saved profile never brings a suggestion along.
    assert.equal(logic.status(Object.assign({}, reply, {saved: true})).suggestedPassword, "");
    assert.equal(logic.status(Object.assign({}, reply, {suggestedPassword: "short"})).suggestedPassword, "");
    for (const bad of [null, [], "x", Object.assign({}, reply, {active: "yes"}), Object.assign({}, reply, {name: 7}),
                       Object.assign({}, reply, {supported: false}), Object.assign({}, reply, {reason: "wifi-off"})])
        assert.equal(logic.status(bad), null, JSON.stringify(bad));
    const off = logic.status(Object.assign({}, reply, {supported: false, reason: "wifi-off"}));
    assert.match(logic.reasonText(off), /Wi-Fi가 꺼져/);
    assert.match(logic.reasonText(Object.assign({}, off, {reason: "ap-unsupported"})), /AP 모드/);
    assert.equal(logic.reasonText(logic.status(reply)), "");
});

test("summary and warning describe what will happen", () => {
    const state = logic.status(reply);
    assert.equal(logic.summary(null, "status"), "상태를 확인하는 중…");
    assert.equal(logic.summary(state, ""), "꺼짐");
    assert.equal(logic.summary(state, "start"), "핫스팟을 켜는 중…");
    assert.equal(logic.summary(Object.assign({}, state, {active: true}), ""), "켜짐 · ‘Hotspot-mm’");
    assert.match(logic.warning(state), /‘Home’ 연결이 끊어지고/);
    assert.match(logic.warning(Object.assign({}, state, {current: ""})), /^이 Wi-Fi 장치는/);
    assert.equal(logic.warning(Object.assign({}, state, {disconnects: false})), "");
    assert.equal(logic.warning(Object.assign({}, state, {active: true})), "");
    assert.equal(logic.warning(null), "");
});

test("failures use the daemon's message and say when authorization was refused", () => {
    const denied = {ok: false, error: "not-authorized", message: "권한이 확인되지 않아 핫스팟을 바꾸지 않았습니다."};
    assert.equal(logic.failure(denied), denied.message);
    assert.ok(logic.denied(denied));
    assert.ok(!logic.denied({ok: false, error: "rejected"}));
    assert.match(logic.failure({ok: false, error: "timeout"}), /끝나지 않았습니다/);
    assert.match(logic.failure({ok: false, error: "process-exit"}), /응답하지 않았습니다/);
    assert.equal(logic.failure(null), "핫스팟 요청을 완료하지 못했습니다.");
});
