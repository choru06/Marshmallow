// SPDX-License-Identifier: MIT
// What the keyboard accessibility card accepts from its helper, what it asks
// the helper for, and what it says. The helper itself is
// tests/test_keyboard_access_settings.py.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Logic = require("./qml_js_loader")("KeyboardAccessLogic.js");

const plain = value => JSON.parse(JSON.stringify(value));
const revision = "ab".repeat(32);
const next = "cd".repeat(32);
const values = {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false};
const unset = {sticky_keys: "default", bounce_keys_ms: "default", slow_keys_ms: "default", mouse_keys: "default", right_alt_hangul: "default"};
const written = {sticky_keys: "config", bounce_keys_ms: "config", slow_keys_ms: "config", mouse_keys: "config", right_alt_hangul: "config"};
function reply(change) {
    return Object.assign({ok: true, values: Object.assign({}, values), sources: Object.assign({}, unset),
                          revision, writable: true, reason: "", accepted: true, path: "/c/marshmallow/compositor.toml"},
                         change || {});
}
function known(change) { return Logic.state(reply(change)); }
function applied(change) {
    return Object.assign({ok: true, event: "applied", values: Object.assign({}, values),
                          sources: Object.assign({}, written), revision: next, reload: "confirmed"}, change || {});
}

test("a complete reply is kept as it is", () => {
    assert.deepEqual(plain(known()), {values, sources: unset, revision, writable: true, reason: "", accepted: true});
    assert.deepEqual(plain(known({values: {sticky_keys: true, bounce_keys_ms: 2000, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}, sources: written})).values,
                     {sticky_keys: true, bounce_keys_ms: 2000, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false});
    assert.equal(known({accepted: null}).accepted, null);
    assert.equal(known({accepted: "yes"}).accepted, null, "only a plain true or false says what the compositor thinks");
    assert.equal(known({revision: "missing"}).revision, "missing");
    const blocked = known({writable: false, reason: "unsupported-layout", revision: "",
                           sources: {sticky_keys: "unknown", bounce_keys_ms: "unknown", slow_keys_ms: "unknown", mouse_keys: "unknown", right_alt_hangul: "unknown"}});
    assert.deepEqual([blocked.writable, blocked.revision, Logic.editable(blocked)], [false, "", false]);
    // Nothing else of the reply is kept.
    assert.deepEqual(Object.keys(plain(known({extra: "x"}))).sort(),
                     ["accepted", "reason", "revision", "sources", "values", "writable"]);
});

test("a reply that is incomplete or at odds with itself is not used", () => {
    const broken = [
        null, [], "ok", {ok: true},
        reply({ok: false}), reply({ok: 1}),
        reply({writable: "yes"}), reply({reason: 5}), reply({reason: "x".repeat(65)}),
        reply({values: null}), reply({sources: []}),
        reply({values: {sticky_keys: 1, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}}),
        reply({values: {sticky_keys: "true", bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}}),
        reply({values: {sticky_keys: false}}),
        reply({values: {bounce_keys_ms: 0}}),
        reply({values: {sticky_keys: false, bounce_keys_ms: 2001, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}}),
        reply({values: {sticky_keys: false, bounce_keys_ms: -1, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}}),
        reply({values: {sticky_keys: false, bounce_keys_ms: 0.5, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}}),
        reply({values: {sticky_keys: false, bounce_keys_ms: "300", slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}}),
        reply({values: {sticky_keys: false, bounce_keys_ms: null, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}}),
        reply({sources: {sticky_keys: "file", bounce_keys_ms: "config", slow_keys_ms: "default", mouse_keys: "default", right_alt_hangul: "default"}}),
        reply({sources: {sticky_keys: "device", bounce_keys_ms: "config", slow_keys_ms: "default", mouse_keys: "default", right_alt_hangul: "default"}}),
        reply({sources: {sticky_keys: "config"}}),
        reply({revision: "AB".repeat(32)}), reply({revision: "latest"}), reply({revision: 12}),
        reply({revision: ""}),  // writable, yet nothing to hold a change against
    ];
    for (const value of broken) assert.equal(Logic.state(value), null, JSON.stringify(value));
});

test("changes are possible only from a file that can be edited and that the compositor takes", () => {
    assert.equal(Logic.editable(known()), true);
    assert.equal(Logic.editable(known({accepted: null})), true, "no compositor to ask is not a refusal");
    assert.equal(Logic.editable(known({accepted: false})), false);
    assert.equal(Logic.editable(known({writable: false, reason: "safe-mode"})), false);
    assert.equal(Logic.editable(null), false);
    assert.equal(Logic.change(known({accepted: false}), "sticky_keys", true), null);
    assert.equal(Logic.change(null, "sticky_keys", true), null);
});

test("one setting becomes one request, and an unchanged one becomes none", () => {
    assert.deepEqual(plain(Logic.change(known(), "sticky_keys", true)), {sticky_keys: true});
    assert.deepEqual(plain(Logic.change(known(), "bounce_keys_ms", 300)), {bounce_keys_ms: 300});
    // An absent key already means its default: asking for it would change nothing.
    assert.equal(Logic.change(known(), "sticky_keys", false), null);
    assert.equal(Logic.change(known(), "bounce_keys_ms", 0), null);
    assert.equal(Logic.change(known({sources: written}), "sticky_keys", false), null);
    // A value the file states wrongly is worth writing over, even with what is shown.
    const invalid = known({sources: {sticky_keys: "invalid", bounce_keys_ms: "invalid", slow_keys_ms: "invalid", mouse_keys: "invalid", right_alt_hangul: "invalid"}, accepted: null});
    assert.deepEqual(plain(Logic.change(invalid, "sticky_keys", false)), {sticky_keys: false});
    assert.deepEqual(plain(Logic.change(invalid, "bounce_keys_ms", 0)), {bounce_keys_ms: 0});
    for (const [key, value] of [["sticky_keys", 1], ["sticky_keys", "true"], ["sticky_keys", null], ["bounce_keys_ms", "300"],
                                ["bounce_keys_ms", NaN], ["bounce_keys_ms", Infinity], ["bounce_keys_ms", true],
                                ["slow_keys", true], ["screen_reader", ["orca"]], ["__proto__", true]])
        assert.equal(Logic.change(known(), key, value), null, key + " " + String(value));
});

test("a slider amount becomes whole milliseconds within the compositor's limit", () => {
    assert.deepEqual(plain(Logic.change(known(), "bounce_keys_ms", 299.6)), {bounce_keys_ms: 300});
    assert.deepEqual(plain(Logic.change(known(), "bounce_keys_ms", 50.0000001)), {bounce_keys_ms: 50});
    assert.deepEqual(plain(Logic.change(known(), "bounce_keys_ms", 99999)), {bounce_keys_ms: 2000});
    assert.equal(Logic.change(known(), "bounce_keys_ms", -40), null, "below nothing is off, which it already is");
    assert.deepEqual(plain(Logic.change(known({values: {sticky_keys: false, bounce_keys_ms: 75, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}, sources: written}),
                                        "bounce_keys_ms", -40)), {bounce_keys_ms: 0});
    assert.equal(Logic.bounceValue(1000), 1000);
    assert.ok(Number.isNaN(Logic.bounceValue("300")) && Number.isNaN(Logic.bounceValue(NaN)));
});

test("reset is offered only while something is on or wrongly written", () => {
    assert.equal(Logic.differs(known()), false, "absent keys are the defaults already");
    assert.equal(Logic.differs(known({sources: written})), false);
    assert.equal(Logic.differs(known({values: {sticky_keys: true, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}, sources: written})), true);
    assert.equal(Logic.differs(known({values: {sticky_keys: false, bounce_keys_ms: 50, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}, sources: written})), true);
    assert.equal(Logic.differs(known({sources: {sticky_keys: "default", bounce_keys_ms: "invalid", slow_keys_ms: "default", mouse_keys: "default", right_alt_hangul: "default"}})), true);
    assert.equal(Logic.differs(null), false);
});

test("the helper is asked with an exact command", () => {
    const script = "/s/standalone/keyboard_access_settings.py";
    assert.deepEqual(plain(Logic.command(script, "get", null, "")), ["python3", "-B", script, "get"]);
    assert.deepEqual(plain(Logic.command(script, "set", {sticky_keys: true}, revision)),
                     ["python3", "-B", script, "set", '{"sticky_keys":true}', "--expected", revision]);
    assert.deepEqual(plain(Logic.command(script, "set", {bounce_keys_ms: 300}, "missing")),
                     ["python3", "-B", script, "set", '{"bounce_keys_ms":300}', "--expected", "missing"]);
    assert.deepEqual(plain(Logic.command(script, "reset", null, revision)),
                     ["python3", "-B", script, "reset", "--expected", revision]);
    for (const [name, verb, request, expected] of [
        ["", "get", null, ""], [null, "get", null, ""], ["bad\0name", "get", null, ""],
        [script, "set", {sticky_keys: true}, ""], [script, "set", {sticky_keys: true}, "latest"],
        [script, "set", {}, revision], [script, "set", null, revision], [script, "set", [], revision],
        [script, "set", {sticky_keys: 1}, revision], [script, "set", {bounce_keys_ms: 2001}, revision],
        [script, "set", {bounce_keys_ms: 12.5}, revision], [script, "set", {slow_keys: true}, revision],
        [script, "reset", null, ""], [script, "delete", null, revision], [script, "confirm", null, revision]])
        assert.equal(Logic.command(name, verb, request, expected), null, JSON.stringify([name, verb, request, expected]));
    // No confirm-or-revert step: nothing waits for an answer.
    assert.equal(JSON.stringify(Logic.command(script, "set", {sticky_keys: true}, revision)).includes("interactive"), false);
});

test("the helper's one reply says how a change ended", () => {
    const done = Logic.outcome(applied({values: {sticky_keys: true, bounce_keys_ms: 300, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}}));
    assert.deepEqual(plain(done), {kind: "applied", reload: "confirmed",
                                   snapshot: {values: {sticky_keys: true, bounce_keys_ms: 300, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}, sources: written, revision: next}});
    assert.equal(Logic.outcome(applied({reload: "requested"})).reload, "requested");
    assert.equal(Logic.outcome(applied({reload: "unchanged", revision: "missing", sources: unset})).kind, "applied");
    assert.deepEqual(plain(Logic.outcome({ok: false, event: "failed", error: "conflict"})), {kind: "failed", error: "conflict"});
    // What the process runner reports when the helper never answered.
    for (const code of ["timeout", "process-exit", "invalid-response"])
        assert.deepEqual(plain(Logic.outcome({ok: false, error: code})), {kind: "failed", error: code});
    // Anything else is a failure without a reason; nothing in it is believed.
    for (const value of [null, undefined, [], "applied", 7, {}, {ok: true}, {ok: true, event: "kept"},
                         applied({values: {sticky_keys: true}}), applied({revision: ""}), applied({revision: "latest"}),
                         applied({reload: "maybe"}), applied({reload: undefined}), applied({sources: {}}),
                         applied({ok: "true"}), {ok: false, error: "<b>rm -rf</b>"}, {ok: false, error: 7},
                         {ok: false, error: "x".repeat(41)}, {ok: false}])
        assert.deepEqual(plain(Logic.outcome(value)), {kind: "failed", error: ""}, JSON.stringify(value));
    // A failure reply with ok:true is not a failure code to show.
    assert.deepEqual(plain(Logic.outcome({ok: true, event: "failed", error: "conflict"})), {kind: "failed", error: ""});
});

test("a change replaces what is known and keeps what only a read can tell", () => {
    const seen = known({accepted: null});
    const result = Logic.outcome(applied({values: {sticky_keys: true, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false},
                                          sources: {sticky_keys: "config", bounce_keys_ms: "default", slow_keys_ms: "default", mouse_keys: "default", right_alt_hangul: "default"}}));
    assert.deepEqual(plain(Logic.merged(seen, result)),
                     {values: {sticky_keys: true, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false}, sources: {sticky_keys: "config", bounce_keys_ms: "default", slow_keys_ms: "default", mouse_keys: "default", right_alt_hangul: "default"},
                      revision: next, writable: true, reason: "", accepted: null});
    assert.equal(Logic.merged(seen, Logic.outcome({ok: false, event: "failed", error: "busy"})), seen);
    assert.equal(Logic.merged(seen, null), seen);
    assert.equal(Logic.merged(null, result), null);
});

test("every sentence is the card's own", () => {
    assert.equal(Logic.reasonText(known()), "");
    assert.equal(Logic.reasonText(null), "");
    assert.match(Logic.reasonText(known({accepted: false})), /컴포지터가 받아들이지 않는/);
    assert.match(Logic.reasonText(known({writable: false, reason: "safe-mode"})), /안전 모드/);
    assert.match(Logic.reasonText(known({writable: false, reason: "unsupported-layout", revision: ""})), /접근성 부분.*형식/);
    assert.match(Logic.reasonText(known({writable: false, reason: "symlink"})), /파일에서 직접/);
    assert.match(Logic.reasonText(known({writable: false, reason: "unsupported-file", revision: ""})), /파일에서 직접/);
    assert.equal(Logic.reasonText(known({writable: false, reason: "<b>rm -rf</b>"})), "지금은 여기서 바꿀 수 없어요.");

    const texts = new Set();
    for (const code of ["conflict", "busy", "config-rejected", "reload-failed", "reload-timeout", "compositor-unavailable",
                        "restore-failed", "safe-mode", "unsupported-layout", "unsupported-file", "symlink", "timeout",
                        "process-exit", "invalid-response", "write-failed", "anything-else", ""]) {
        const text = Logic.failureText(code);
        assert.ok(text.length > 0 && (code === "" || !text.includes(code)), code);
        assert.match(text, /요\.$/, code);
        texts.add(text);
    }
    assert.ok(texts.size >= 8);
    assert.notEqual(Logic.failureText("restore-failed"), Logic.failureText("reload-failed"));
    assert.equal(Logic.failureText("write-failed"), Logic.failureText(""));

    assert.equal(Logic.outcomeText(Logic.outcome(applied())), "바꿨어요.");
    assert.equal(Logic.outcomeText(Logic.outcome(applied({reload: "requested"}))), "바꿨어요.");
    assert.equal(Logic.outcomeText(Logic.outcome(applied({reload: "unchanged"}))), "이미 그렇게 되어 있어요.");
    assert.equal(Logic.outcomeText({kind: "failed", error: "busy"}), Logic.failureText("busy"));
    assert.equal(Logic.outcomeText(Logic.outcome(null)), Logic.failureText(""));
    assert.equal(Logic.outcomeText(null), "");
});

test("a wrongly written value is said, not hidden", () => {
    const seen = known({sources: {sticky_keys: "config", bounce_keys_ms: "invalid", slow_keys_ms: "default", mouse_keys: "default", right_alt_hangul: "default"}});
    assert.equal(Logic.sourceNote(seen, "bounce_keys_ms", ""), "파일에 적힌 값이 올바르지 않아요.");
    assert.equal(Logic.sourceNote(seen, "bounce_keys_ms", "설명."), "설명. 파일에 적힌 값이 올바르지 않아요.");
    assert.equal(Logic.sourceNote(seen, "sticky_keys", "설명."), "설명.");
    assert.equal(Logic.sourceNote(null, "sticky_keys"), "");
});

test("the interval is shown as it is, on or off the slider's steps", () => {
    assert.equal(Logic.bounceLabel(0), "끄기");
    assert.equal(Logic.bounceLabel(50), "0.05초");
    assert.equal(Logic.bounceLabel(300), "0.3초");
    assert.equal(Logic.bounceLabel(350.0000001), "0.35초");
    assert.equal(Logic.bounceLabel(1000), "1초");
    // Written by hand: not a step of the slider, and still what the compositor uses.
    assert.equal(Logic.bounceLabel(75), "0.075초");
    assert.equal(Logic.bounceLabel(1), "0.001초");
    assert.equal(Logic.bounceLabel(1250), "1.25초");
    assert.equal(Logic.bounceLabel(2000), "2초");
    for (const junk of [NaN, undefined, null, "300", -5]) assert.equal(Logic.bounceLabel(junk), "끄기", String(junk));
    // Every step of the slider has a short label of its own.
    const labels = new Set();
    for (let ms = 0; ms <= Logic.bounceSliderMax; ms += Logic.bounceStep) {
        const label = Logic.bounceLabel(ms);
        assert.match(label, /^(끄기|\d(\.\d{1,2})?초)$/, String(ms));
        labels.add(label);
    }
    assert.equal(labels.size, Logic.bounceSliderMax / Logic.bounceStep + 1);
});

test("the slider ends at one second unless the file already holds more", () => {
    assert.equal(Logic.bounceStep, 50);
    assert.equal(Logic.bounceSliderMax, 1000);
    for (const ms of [0, 50, 75, 999, 1000, NaN, undefined, -1]) assert.equal(Logic.bounceMaximum(ms), 1000, String(ms));
    assert.equal(Logic.bounceMaximum(1001), 1050);
    assert.equal(Logic.bounceMaximum(1500), 1500);
    assert.equal(Logic.bounceMaximum(1975), 2000);
    assert.equal(Logic.bounceMaximum(2000), 2000);
    assert.equal(Logic.bounceMaximum(99999), 2000, "never past the compositor's limit");
    // The range always holds the value and is a whole number of steps.
    for (let ms = 0; ms <= Logic.maxBounceMs; ms += 25) {
        const maximum = Logic.bounceMaximum(ms);
        assert.ok(maximum >= ms && maximum <= Logic.maxBounceMs && maximum % Logic.bounceStep === 0, String(ms));
    }
});

test("slow keys are asked for, bounded and shown like the other interval", () => {
    assert.deepEqual(plain(Logic.change(known(), "slow_keys_ms", 300)), {slow_keys_ms: 300});
    assert.equal(Logic.change(known(), "slow_keys_ms", 0), null, "absent already means off");
    assert.deepEqual(plain(Logic.change(known(), "slow_keys_ms", 299.6)), {slow_keys_ms: 300});
    assert.deepEqual(plain(Logic.change(known(), "slow_keys_ms", 99999)), {slow_keys_ms: 2000});
    const on = known({values: {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 250, mouse_keys: false, right_alt_hangul: false}, sources: written});
    assert.equal(Logic.change(on, "slow_keys_ms", 250), null, "already so");
    assert.deepEqual(plain(Logic.change(on, "slow_keys_ms", -40)), {slow_keys_ms: 0});
    assert.equal(Logic.differs(on), true);
    const wrong = known({sources: {sticky_keys: "default", bounce_keys_ms: "default", slow_keys_ms: "invalid", mouse_keys: "default", right_alt_hangul: "default"}});
    assert.deepEqual(plain(Logic.change(wrong, "slow_keys_ms", 0)), {slow_keys_ms: 0}, "a wrong line is put right");
    assert.equal(Logic.differs(wrong), true);
    for (const value of ["300", NaN, Infinity, true, null, undefined])
        assert.equal(Logic.change(known(), "slow_keys_ms", value), null, String(value));
    // One setting to a request: the other two are left out of it.
    assert.deepEqual(plain(Logic.command("/s/keyboard_access_settings.py", "set", {slow_keys_ms: 300}, revision)),
                     ["python3", "-B", "/s/keyboard_access_settings.py", "set", '{"slow_keys_ms":300}', "--expected", revision]);
    for (const request of [{slow_keys_ms: 2001}, {slow_keys_ms: -1}, {slow_keys_ms: 12.5}, {slow_keys_ms: "300"}])
        assert.equal(Logic.command("/s/keyboard_access_settings.py", "set", request, revision), null, JSON.stringify(request));
    // A reply has to carry it, within the limit.
    for (const broken of [reply({values: {sticky_keys: false, bounce_keys_ms: 0}}),
                          reply({values: {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 2001, mouse_keys: false, right_alt_hangul: false}}),
                          reply({values: {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: true}}),
                          reply({sources: {sticky_keys: "default", bounce_keys_ms: "default"}}),
                          reply({sources: {sticky_keys: "default", bounce_keys_ms: "default", slow_keys_ms: "device", mouse_keys: "default", right_alt_hangul: "default"}})])
        assert.equal(Logic.state(broken), null, JSON.stringify(broken));

    assert.equal(Logic.slowValue(1000), 1000);
    assert.ok(Number.isNaN(Logic.slowValue("300")) && Number.isNaN(Logic.slowValue(NaN)));
    assert.equal(Logic.slowLabel(0), "끄기");
    assert.equal(Logic.slowLabel(300), "0.3초");
    assert.equal(Logic.slowLabel(75), "0.075초");
    assert.equal(Logic.slowLabel(2000), "2초");
    for (const junk of [NaN, undefined, null, "300", -5]) assert.equal(Logic.slowLabel(junk), "끄기", String(junk));
    assert.deepEqual([Logic.slowStep, Logic.slowSliderMax], [50, 1000]);
    for (const ms of [0, 50, 75, 1000, NaN, undefined, -1]) assert.equal(Logic.slowMaximum(ms), 1000, String(ms));
    assert.equal(Logic.slowMaximum(1001), 1050);
    assert.equal(Logic.slowMaximum(99999), 2000, "never past the compositor's limit");
    for (let ms = 0; ms <= Logic.maxSlowMs; ms += 25) {
        const maximum = Logic.slowMaximum(ms);
        assert.ok(maximum >= ms && maximum <= Logic.maxSlowMs && maximum % Logic.slowStep === 0, String(ms));
    }
});

test("mouse keys are a switch like sticky keys", () => {
    assert.deepEqual(plain(Logic.change(known(), "mouse_keys", true)), {mouse_keys: true});
    assert.equal(Logic.change(known(), "mouse_keys", false), null, "absent already means off");
    const on = known({values: {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: true, right_alt_hangul: false}, sources: written});
    assert.equal(Logic.change(on, "mouse_keys", true), null, "already so");
    assert.deepEqual(plain(Logic.change(on, "mouse_keys", false)), {mouse_keys: false});
    assert.equal(Logic.differs(on), true);
    const wrong = known({sources: {sticky_keys: "default", bounce_keys_ms: "default", slow_keys_ms: "default", mouse_keys: "invalid", right_alt_hangul: "invalid"}});
    assert.deepEqual(plain(Logic.change(wrong, "mouse_keys", false)), {mouse_keys: false}, "a wrong line is put right");
    assert.equal(Logic.differs(wrong), true);
    assert.equal(Logic.sourceNote(wrong, "mouse_keys", "설명"), "설명 파일에 적힌 값이 올바르지 않아요.");
    assert.equal(Logic.sourceNote(on, "mouse_keys", "설명"), "설명");
    for (const value of [1, 0, "true", null, undefined, NaN])
        assert.equal(Logic.change(known(), "mouse_keys", value), null, String(value));
    // One setting to a request: the others are left out of it.
    assert.deepEqual(plain(Logic.command("/s/keyboard_access_settings.py", "set", {mouse_keys: true}, revision)),
                     ["python3", "-B", "/s/keyboard_access_settings.py", "set", '{"mouse_keys":true}', "--expected", revision]);
    for (const request of [{mouse_keys: 1}, {mouse_keys: "true"}, {mouse_keys: null}, {mousekeys: true}])
        assert.equal(Logic.command("/s/keyboard_access_settings.py", "set", request, revision), null, JSON.stringify(request));
    // A reply has to carry it as a plain true or false.
    for (const broken of [reply({values: {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 0}}),
                          reply({values: {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: 1}}),
                          reply({values: {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: "false", right_alt_hangul: "false"}}),
                          reply({sources: {sticky_keys: "default", bounce_keys_ms: "default", slow_keys_ms: "default"}}),
                          reply({sources: {sticky_keys: "default", bounce_keys_ms: "default", slow_keys_ms: "default", mouse_keys: "device", right_alt_hangul: "device"}})])
        assert.equal(Logic.state(broken), null, JSON.stringify(broken));
    // "기본값으로" turns it off with the rest.
    assert.equal(Logic.defaults.mouse_keys, false);
    assert.deepEqual(plain(Logic.outcome(applied({values: {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: true, right_alt_hangul: false}})).snapshot.values),
                     {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: true, right_alt_hangul: false});
});

test("names, defaults and the limit are the helper's", () => {
    const helper = fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/keyboard_access_settings.py"), "utf8");
    const names = [.../^KEYS = \{([^}]*)\}$/m.exec(helper)[1].matchAll(/"([a-z_]+)":/g)].map(match => match[1]);
    assert.deepEqual(plain(Logic.keys), names);
    const defaults = {};
    for (const match of /^DEFAULTS = \{([^}]*)\}$/m.exec(helper)[1].matchAll(/"([a-z_]+)": (True|False|\d+)/g))
        defaults[match[1]] = match[2] === "True" ? true : match[2] === "False" ? false : Number(match[2]);
    assert.deepEqual(plain(Logic.defaults), defaults);
    assert.equal(Number(/^MAX_BOUNCE_MS = (\d+)$/m.exec(helper)[1]), Logic.maxBounceMs);
    assert.equal(Number(/^MAX_SLOW_MS = (\d+)$/m.exec(helper)[1]), Logic.maxSlowMs);
    assert.ok(Logic.slowSliderMax <= Logic.maxSlowMs && Logic.slowSliderMax % Logic.slowStep === 0);
    for (const key of Logic.keys) assert.equal(Logic.validValue(key, Logic.defaults[key]), true, key);
    assert.ok(Logic.bounceSliderMax <= Logic.maxBounceMs && Logic.bounceSliderMax % Logic.bounceStep === 0);
    // The reply words the card reads are the ones the helper prints.
    for (const word of ['"applied"', '"failed"', '"unchanged"', '"config"', '"default"', '"invalid"', '"unknown"'])
        assert.ok(helper.includes(word), word);
    // The card runs the helper it names, with the verbs the helper takes.
    const card = fs.readFileSync(path.join(__dirname, "../companion-shell/KeyboardAccessCard.qml"), "utf8");
    assert.ok(card.includes('Quickshell.shellPath("standalone/keyboard_access_settings.py")'));
    for (const verb of ["get", "set", "reset"]) assert.ok(helper.includes('"' + verb + '"'), verb);
    assert.equal(/stdinEnabled|\.write\(|console\./.test(card), false, "nothing is typed to the helper or logged");
});

test("the Hangul key switch is a setting like the other switches", () => {
    assert.deepEqual(plain(Logic.keys), ["sticky_keys", "bounce_keys_ms", "slow_keys_ms", "mouse_keys", "right_alt_hangul"]);
    assert.equal(Logic.defaults.right_alt_hangul, false);
    for (const value of [true, false]) assert.equal(Logic.validValue("right_alt_hangul", value), true);
    for (const value of [1, 0, "true", null, undefined, []]) assert.equal(Logic.validValue("right_alt_hangul", value), false);
    const seen = known();
    assert.deepEqual(plain(Logic.change(seen, "right_alt_hangul", true)), {right_alt_hangul: true});
    assert.equal(Logic.change(seen, "right_alt_hangul", false), null, "already off");
    assert.equal(Logic.change(seen, "right_alt_hangul", "true"), null);
    const on = known({values: Object.assign({}, values, {right_alt_hangul: true}), sources: written});
    assert.deepEqual(plain(Logic.change(on, "right_alt_hangul", false)), {right_alt_hangul: false});
    assert.equal(Logic.differs(on), true, "something to reset");
    // A reply without the key is from an older helper: it is not used at all.
    const older = Object.assign({}, values);
    delete older.right_alt_hangul;
    assert.equal(Logic.state(reply({values: older})), null);
});

test("a setting whose part of the file cannot be edited is said on its row and never asked for", () => {
    const partly = known({sources: Object.assign({}, unset, {right_alt_hangul: "unknown"})});
    assert.equal(Logic.editable(partly), true, "the rest of the card still works");
    assert.equal(Logic.settable(partly, "right_alt_hangul"), false);
    assert.equal(Logic.settable(partly, "sticky_keys"), true);
    assert.equal(Logic.settable(partly, "nothing"), false);
    assert.equal(Logic.change(partly, "right_alt_hangul", true), null);
    assert.deepEqual(plain(Logic.change(partly, "sticky_keys", true)), {sticky_keys: true});
    assert.equal(Logic.sourceNote(partly, "right_alt_hangul", "설명."),
                 "설명. 설정 파일의 이 부분은 여기서 바꿀 수 없는 형식이에요. 파일에서 직접 바꿔 주세요.");
    assert.equal(Logic.sourceNote(partly, "sticky_keys", "설명."), "설명.");
    assert.equal(Logic.differs(partly), false, "an unknown value is not something to reset");
    // A file that cannot be changed at all says so once, for the whole card, not on each row.
    const closed = known({writable: false, reason: "unsupported-layout",
                          sources: {sticky_keys: "unknown", bounce_keys_ms: "unknown", slow_keys_ms: "unknown", mouse_keys: "unknown", right_alt_hangul: "unknown"}});
    assert.equal(Logic.sourceNote(closed, "right_alt_hangul", "설명."), "설명.");
    assert.equal(Logic.settable(closed, "right_alt_hangul"), false);
});
