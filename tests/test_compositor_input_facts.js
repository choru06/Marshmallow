// SPDX-License-Identifier: MIT
// How the shell reads the compositor's input report: the four members at the
// end of `msg status` and in the `input` event of `msg subscribe`. Everything
// else on those lines, and every line that is not such a record, is ignored.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {test} = require("node:test");
const load = require("./qml_js_loader");

const facts = load("standalone/CompositorInputFacts.js");
const plain = value => JSON.parse(JSON.stringify(value));
// The exact lines of the compositor's own tests (compositor/src/ipc.rs).
const statusLine = '{"ok":true,"version":"0.1.0","socket":"wayland-0","backend":"winit","locked":false,"workspace":2,'
    + '"focused_app_id":"org.test","focused_title":null,"window_count":3,"output_count":1,"keyboard_layout":"English (US)",'
    + '"tablet_mode":true,"touch_present":true,"pointing":"touch","text_input_active":false}';
const inputLine = '{"event":"input","tablet_mode":true,"touch_present":true,"pointing":"touch","text_input_active":false}';
const reading = {tabletMode: true, touchPresent: true, pointing: "touch", textInputActive: false};
const unknown = {available: false, tabletMode: false, touchPresent: false, pointing: "pointer", textInputActive: false};

test("nothing is known before the compositor has answered", () => {
    assert.deepEqual(plain(facts.initial()), unknown);
    assert.notEqual(facts.initial(), facts.initial(), "each caller gets its own copy");
});

test("only the Marshmallow compositor in its own session is asked", () => {
    assert.equal(facts.supported(true, "marshmallow"), true);
    for (const [standalone, compositor] of [[false, "marshmallow"], [true, "kwin"], [true, "hyprland"], [true, ""],
                                             ["1", "marshmallow"], [1, "marshmallow"], [true, "Marshmallow"],
                                             [undefined, undefined], [null, "marshmallow"]])
        assert.equal(facts.supported(standalone, compositor), false, JSON.stringify([standalone, compositor]));
});

test("the client is the compositor's own msg command and nothing else", () => {
    assert.deepEqual(plain(facts.command("marshmallow-compositor", "status")), ["marshmallow-compositor", "msg", "status"]);
    assert.deepEqual(plain(facts.command("/opt/m/bin/marshmallow-compositor", "subscribe")),
                     ["/opt/m/bin/marshmallow-compositor", "msg", "subscribe"]);
    for (const request of ["reload", "action quit", "windows", "", null, undefined, 7, "status\n", ["status"]])
        assert.equal(facts.command("marshmallow-compositor", request), null, String(request));
    for (const program of ["", null, undefined, 7, "bad\0name", {}, ["marshmallow-compositor"]])
        assert.equal(facts.command(program, "status"), null, String(program));
});

test("the status reply gives all four values and keeps nothing else", () => {
    const record = plain(facts.status(statusLine));
    assert.deepEqual(record, {kind: "facts", values: reading});
    assert.equal(JSON.stringify(record).includes("org.test"), false, "the focused app is not kept");
    const flipped = statusLine.replace('"tablet_mode":true', '"tablet_mode":false').replace('"pointing":"touch"', '"pointing":"pen"')
        .replace('"text_input_active":false', '"text_input_active":true').replace('"touch_present":true', '"touch_present":false');
    assert.deepEqual(plain(facts.status(flipped).values),
                     {tabletMode: false, touchPresent: false, pointing: "pen", textInputActive: true});
});

test("an older compositor answers without the values and is not asked again", () => {
    const older = '{"ok":true,"version":"0.1.0","socket":"wayland-0","backend":"winit","locked":false,"workspace":1,'
        + '"focused_app_id":null,"focused_title":null,"window_count":0,"output_count":1,"keyboard_layout":"English (US)"}';
    assert.deepEqual(plain(facts.status(older)), {kind: "unsupported"});
    assert.deepEqual(plain(facts.status('{"ok":true}')), {kind: "unsupported"});
    // Some, but not all four: still not a report this shell can use.
    assert.deepEqual(plain(facts.status('{"ok":true,"tablet_mode":false,"touch_present":true}')), {kind: "unsupported"});
    assert.deepEqual(plain(facts.status('{"ok":true,"tablet_mode":false,"touch_present":true,"pointing":"touch"}')), {kind: "unsupported"});
    // A member of the wrong type is a missing member.
    for (const broken of ['"tablet_mode":"false"', '"tablet_mode":0', '"tablet_mode":null'])
        assert.deepEqual(plain(facts.status(statusLine.replace('"tablet_mode":true', broken))), {kind: "unsupported"}, broken);
    assert.deepEqual(plain(facts.status(statusLine.replace('"pointing":"touch"', '"pointing":3'))), {kind: "unsupported"});
});

test("a reply that is not a successful status is worth asking again", () => {
    for (const line of ['{"ok":false,"error":"locked"}', "", "not json", "{", "[]", "null", "7", '"ok"', '{"ok":"true"}',
                        statusLine.replace('"ok":true', '"ok":1'), statusLine.slice(0, 40), " ".repeat(facts.maxLineLength + 1),
                        7, null, undefined, {}, []])
        assert.deepEqual(plain(facts.status(line)), {kind: "failed"}, String(line).slice(0, 40));
    // The compositor's own size limit is still read.
    const padded = statusLine.replace('"ok":true', '"ok":true,"pad":"' + "x".repeat(1000) + '"');
    assert.equal(facts.status(padded).kind, "facts");
    const tooLong = statusLine.replace('"ok":true', '"ok":true,"pad":"' + "x".repeat(facts.maxLineLength) + '"');
    assert.equal(facts.status(tooLong).kind, "failed");
});

test("an unknown pointing device is an ordinary pointer", () => {
    for (const kind of ["pointer", "touch", "pen"]) assert.equal(facts.pointing(kind), kind);
    for (const kind of ["stylus", "TOUCH", "", " touch", "trackball", null, undefined, 1, {}, ["touch"]])
        assert.equal(facts.pointing(kind), "pointer", String(kind));
    assert.equal(facts.status(statusLine.replace('"pointing":"touch"', '"pointing":"eye-tracker"')).values.pointing, "pointer");
    assert.equal(facts.event(inputLine.replace('"pointing":"touch"', '"pointing":"gamepad"')).values.pointing, "pointer");
});

test("the subscription's lines are told apart", () => {
    assert.deepEqual(plain(facts.event('{"ok":true,"subscribed":true}')), {kind: "subscribed"});
    assert.deepEqual(plain(facts.event('{"ok":false,"error":"too many subscribers"}')), {kind: "refused"});
    assert.deepEqual(plain(facts.event(inputLine)), {kind: "input", values: reading, complete: true});
});

test("events that are not about input are ignored, titles and all", () => {
    for (const line of ['{"event":"workspace","workspace":3}',
                        '{"event":"focus","app_id":"org.private","title":"secret title"}',
                        '{"event":"lock","locked":true}', '{"event":"windows_changed","count":4}',
                        '{"event":"outputs_changed","count":2}', '{"event":"config_reloaded"}',
                        // Another event that happens to carry the same member names.
                        '{"event":"focus","tablet_mode":true,"touch_present":true,"pointing":"touch","text_input_active":true}',
                        '{"event":"INPUT","tablet_mode":true}', '{"event":7,"tablet_mode":true}', '{"event":null,"touch_present":true}',
                        // A status-shaped line on the subscription is not an event.
                        statusLine, '{"ok":true}', '{"subscribed":true}', '{"ok":"true","subscribed":true}'])
        assert.deepEqual(plain(facts.event(line)), {kind: "ignored"}, line.slice(0, 60));
});

test("malformed subscription lines are ignored", () => {
    for (const line of ["", " ", "not json", '{"event":"input"', '{"event":"input",}', "[]", "null", "true", "12", '"input"',
                        '[{"event":"input","tablet_mode":true}]', "\u0000", "x".repeat(facts.maxLineLength + 1),
                        7, null, undefined, {}, [], true])
        assert.deepEqual(plain(facts.event(line)), {kind: "ignored"}, String(line).slice(0, 40));
    // An input event without a single usable member says nothing.
    for (const line of ['{"event":"input"}', '{"event":"input","tablet_mode":"yes","pointing":1,"touch_present":null}',
                        '{"event":"input","other":true}'])
        assert.deepEqual(plain(facts.event(line)), {kind: "ignored"}, line);
});

test("a partial input event carries only what it has", () => {
    assert.deepEqual(plain(facts.event('{"event":"input","text_input_active":true}')),
                     {kind: "input", values: {textInputActive: true}, complete: false});
    assert.deepEqual(plain(facts.event('{"event":"input","pointing":"pen","tablet_mode":false,"touch_present":"x"}')),
                     {kind: "input", values: {tabletMode: false, pointing: "pen"}, complete: false});
    // Members inherited from a prototype are not the compositor's.
    assert.deepEqual(plain(facts.event('{"event":"input","__proto__":{"tablet_mode":true},"touch_present":true}')),
                     {kind: "input", values: {touchPresent: true}, complete: false});
});

test("a complete reading makes the report available", () => {
    const first = facts.merge(facts.initial(), reading);
    assert.deepEqual(plain(first), Object.assign({available: true}, reading));
    const next = facts.merge(first, {tabletMode: false, touchPresent: true, pointing: "pointer", textInputActive: true});
    assert.deepEqual(plain(next), {available: true, tabletMode: false, touchPresent: true, pointing: "pointer", textInputActive: true});
    assert.deepEqual(plain(first), Object.assign({available: true}, reading), "the earlier reading is not changed in place");
});

test("a partial reading only refreshes a report that is already available", () => {
    assert.deepEqual(plain(facts.merge(facts.initial(), {textInputActive: true})), unknown);
    assert.deepEqual(plain(facts.merge(facts.initial(), {tabletMode: true, touchPresent: true, pointing: "touch"})), unknown);
    const known = facts.merge(facts.initial(), reading);
    assert.deepEqual(plain(facts.merge(known, {textInputActive: true})),
                     {available: true, tabletMode: true, touchPresent: true, pointing: "touch", textInputActive: true});
    assert.deepEqual(plain(facts.merge(known, {pointing: "laser"})).pointing, "pointer");
    // Nothing readable changes nothing.
    for (const values of [{}, null, undefined, 7, "touch", [], {tabletMode: "true", pointing: 3, other: true}])
        assert.deepEqual(plain(facts.merge(known, values)), plain(known), JSON.stringify(values));
    // A value of the wrong type never slips in, complete or not.
    assert.deepEqual(plain(facts.merge(facts.initial(), {tabletMode: 1, touchPresent: true, pointing: "touch", textInputActive: false})), unknown);
});

test("whatever is handed in, a reading has exactly the five members", () => {
    for (const junk of [null, undefined, 7, "x", [], {available: "yes", tabletMode: 1, touchPresent: "true", pointing: "x", textInputActive: {}}]) {
        assert.deepEqual(plain(facts.sanitize(junk)), unknown, JSON.stringify(junk));
        assert.deepEqual(plain(facts.merge(junk, {})), unknown, JSON.stringify(junk));
    }
    const extra = facts.sanitize({available: true, tabletMode: true, touchPresent: true, pointing: "pen", textInputActive: true,
                                  focused_title: "secret"});
    assert.deepEqual(Object.keys(plain(extra)).sort(), ["available", "pointing", "tabletMode", "textInputActive", "touchPresent"]);
});

test("readings compare by value", () => {
    const known = facts.merge(facts.initial(), reading);
    assert.equal(facts.same(known, Object.assign({available: true}, reading)), true);
    assert.equal(facts.same(facts.initial(), null), true);
    for (const change of [{available: false}, {tabletMode: false}, {touchPresent: false}, {pointing: "pen"}, {textInputActive: true}])
        assert.equal(facts.same(known, Object.assign({}, known, change)), false, JSON.stringify(change));
});

test("the subscription is retried with growing waits", () => {
    const delays = [];
    for (let attempt = 0; facts.retryDelay(attempt, false) >= 0; attempt++) {
        delays.push(facts.retryDelay(attempt, false));
        assert.ok(delays.length < 10, "a report that never worked is given up");
    }
    assert.ok(delays.length >= 2 && delays.length <= 6);
    assert.ok(delays[0] >= 500);
    for (let index = 1; index < delays.length; index++) assert.ok(delays[index] > delays[index - 1]);
    // One that has worked keeps being asked for, at the longest wait.
    const last = delays[delays.length - 1];
    for (let attempt = 0; attempt < delays.length; attempt++) assert.equal(facts.retryDelay(attempt, true), delays[attempt]);
    for (const attempt of [delays.length, delays.length + 1, 50, 100000]) assert.equal(facts.retryDelay(attempt, true), last);
    assert.ok(last >= 10000 && last <= 120000);
    for (const invalid of [-1, 1.5, "0", null, undefined, NaN, Infinity])
        for (const reached of [true, false]) assert.equal(facts.retryDelay(invalid, reached), -1);
    for (const reached of ["true", 1, null, undefined]) assert.equal(facts.retryDelay(delays.length, reached), -1);
});

test("the shell-side reader matches what the compositor branch prints", () => {
    // The member names are the compositor's wire format; a rename there must
    // be made here too. They are spelled out once, in read().
    const source = fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/CompositorInputFacts.js"), "utf8");
    for (const member of ["tablet_mode", "touch_present", "pointing", "text_input_active"])
        assert.ok(source.includes("object." + member), member);
    const state = fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/CompositorInputState.qml"), "utf8");
    assert.ok(state.includes('Quickshell.env("MARSHMALLOW_STANDALONE") === "1"'));
    assert.ok(state.includes('Quickshell.env("MARSHMALLOW_COMPOSITOR")'));
    assert.ok(state.includes('Quickshell.env("MARSHMALLOW_COMPOSITOR_BIN") || "marshmallow-compositor"'));
    // The reader only ever asks for these two; it sends no action and writes nothing.
    assert.deepEqual(state.match(/Facts\.command\(source\.program, "[a-z]+"\)/g),
                     ['Facts.command(source.program, "subscribe")', 'Facts.command(source.program, "status")']);
    assert.equal(state.includes("stdinEnabled"), false);
    assert.equal(/console\.(log|warn|info|error)/.test(state), false, "lines from the compositor are never logged");
});
