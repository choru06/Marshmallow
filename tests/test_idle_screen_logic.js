// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const logic = require("./qml_js_loader")("standalone/IdleScreenLogic.js");
const schema = require("./qml_js_loader")("SettingsSchema.js");
const plain = v => JSON.parse(JSON.stringify(v));

test("each power source keeps its own dim and screen-off times", () => {
    const values = {idleDimAcMinutes:10, idleOffAcMinutes:30, idleDimBatteryMinutes:1, idleOffBatteryMinutes:2};
    assert.deepEqual(plain(logic.profile(values, false)), {source:"ac", dim:10, off:30});
    assert.deepEqual(plain(logic.profile(values, true)), {source:"battery", dim:1, off:2});
    // Only an explicit battery reading selects the battery times; a desk
    // without a battery (or an unknown reading) uses 전원 연결.
    for (const unknown of [undefined, null, "true", 1])
        assert.equal(logic.profile(values, unknown).source, "ac");
});

test("defaults are conservative and match the settings schema", () => {
    const defaults = schema.normalize({});
    assert.deepEqual(plain(logic.profile(defaults, false)), {source:"ac", dim:5, off:10});
    assert.deepEqual(plain(logic.profile(defaults, true)), {source:"battery", dim:2, off:5});
    for (const from of ["ac", "battery"])
        assert.ok(logic.defaults[from].dim < logic.defaults[from].off, from);
    // A damaged or missing value falls back to that source's default, 0 stays 안 함.
    assert.deepEqual(plain(logic.profile({idleDimAcMinutes:0, idleOffAcMinutes:"10"}, false)), {source:"ac", dim:0, off:10});
    assert.deepEqual(plain(logic.profile(null, true)), {source:"battery", dim:2, off:5});
});

test("only the offered minutes are valid", () => {
    assert.deepEqual(plain(logic.choices), [0, 1, 2, 5, 10, 15, 30]);
    for (const bad of [-1, 3, 60, 1.5, "5", null, undefined, NaN, Infinity, true])
        assert.equal(logic.valid(bad), false, String(bad));
    assert.equal(logic.label(0), "안 함");
    assert.equal(logic.label(15), "15분");
});

test("the effective order shows dim, screen off and the unchanged lock time", () => {
    const plan = logic.schedule(5, 10, 15, true);
    assert.deepEqual(plain(plan.steps), [{kind:"dim",minutes:5},{kind:"off",minutes:10},{kind:"lock",minutes:15}]);
    assert.equal(logic.summary(plan), "5분 뒤 어둡게 → 10분 뒤 화면 끄기 → 15분 뒤 잠금");
    assert.deepEqual(plain(logic.notes(plan)), []);
    // Screen off after the lock is fine; the lock time is only shown.
    const late = logic.schedule(2, 30, 5, true);
    assert.equal(logic.summary(late), "2분 뒤 어둡게 → 5분 뒤 잠금 → 30분 뒤 화면 끄기");
    assert.equal(late.lock, 5);
    // Equal times keep dim, off, lock order.
    assert.deepEqual(plain(logic.schedule(0, 10, 10, true).steps.map(s => s.kind)), ["off", "lock"]);
});

test("dimming at or after screen off is skipped and said so", () => {
    for (const [dim, off] of [[10, 10], [15, 5]]) {
        const plan = logic.schedule(dim, off, 0, true);
        assert.equal(plan.dim, 0);
        assert.equal(plan.dimSkipped, true);
        assert.deepEqual(plain(plan.steps), [{kind:"off", minutes:off}]);
        assert.ok(logic.notes(plan).some(note => note.includes("건너뜁니다")));
    }
    // With screen off disabled, dimming alone stays.
    assert.deepEqual(plain(logic.schedule(10, 0, 0, true).steps), [{kind:"dim", minutes:10}]);
});

test("without output power control there is no screen-off stage", () => {
    const plan = logic.schedule(5, 10, 0, false);
    assert.equal(plan.off, 0);
    assert.equal(plan.offUnsupported, true);
    assert.deepEqual(plain(plan.steps), [{kind:"dim", minutes:5}]);
    assert.ok(logic.notes(plan).some(note => note.includes("어둡게만")));
    // A dim that only lost to the unsupported off is kept, not skipped.
    assert.equal(logic.schedule(10, 5, 0, false).dim, 10);
    assert.equal(logic.schedule(0, 0, 0, false).offUnsupported, false);
});

test("disabled and invalid values never produce a stage", () => {
    const off = logic.schedule(0, 0, 0, true);
    assert.deepEqual(plain(off.steps), []);
    assert.equal(logic.summary(off), "사용하지 않아도 화면을 그대로 둡니다.");
    const bad = logic.schedule(3, "10", 7, true);
    assert.deepEqual(plain(bad.steps), []);
    assert.equal(logic.summary(null), "사용하지 않아도 화면을 그대로 둡니다.");
    assert.ok(logic.notes(logic.schedule(10, 0, 5, true)).some(note => note.includes("잠금 화면")));
});

test("idle phases: screen off wins, and anything that stops watching wakes", () => {
    const base = {watching:true, dim:2, off:5, dimIdle:false, offIdle:false};
    assert.equal(logic.phase(base), "awake");
    assert.equal(logic.phase({...base, dimIdle:true}), "dim");
    assert.equal(logic.phase({...base, dimIdle:true, offIdle:true}), "off");
    assert.equal(logic.phase({...base, dimIdle:true, offIdle:true, watching:false}), "awake");
    assert.equal(logic.phase({...base, offIdle:true, off:0}), "awake");
    assert.equal(logic.phase({...base, dimIdle:true, dim:0}), "awake");
    assert.equal(logic.phase(null), "awake");
});

test("the display is asked once per idle period and woken only if this shell darkened it", () => {
    const at = (phase, extra) => logic.powerRequest({supported:true, busy:false, phase, owesWake:false, attempted:false, ...extra});
    assert.equal(at("off"), "off");
    assert.equal(at("off", {attempted:true}), "", "no retry after a refusal in the same period");
    assert.equal(at("off", {owesWake:true}), "");
    assert.equal(at("dim", {owesWake:true}), "on");
    assert.equal(at("awake", {owesWake:true}), "on");
    assert.equal(at("awake"), "", "input already woke the compositor; nothing to undo");
    assert.equal(at("off", {busy:true}), "");
    assert.equal(at("awake", {owesWake:true, busy:true}), "");
    assert.equal(at("off", {supported:false}), "");
    assert.equal(logic.powerRequest(null), "");
});

test("a power source switch selects the other profile in one step", () => {
    const values = schema.normalize({idleDimBatteryMinutes:1, idleOffBatteryMinutes:0});
    const plugged = logic.schedule(...Object.values(logic.profile(values, false)).slice(1), 10, true);
    const unplugged = logic.schedule(...Object.values(logic.profile(values, true)).slice(1), 10, true);
    assert.equal(logic.summary(plugged), "5분 뒤 어둡게 → 10분 뒤 화면 끄기 → 10분 뒤 잠금");
    assert.equal(logic.summary(unplugged), "1분 뒤 어둡게 → 10분 뒤 잠금");
});
