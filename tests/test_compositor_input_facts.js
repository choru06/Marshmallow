// SPDX-License-Identifier: MIT
// How the shell reads the compositor's input report: the four members at the
// end of `msg status` and in the `input` event of `msg subscribe`, and what
// sticky keys is holding (the `sticky_keys` member and event). Everything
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

// The exact lines of the compositor's own tests (compositor/src/ipc.rs).
const stickyStatusLine = '{"ok":true,"version":"0.1.0","socket":"wayland-0","backend":"winit","locked":false,"workspace":2,'
    + '"focused_app_id":"org.test","focused_title":null,"window_count":3,"output_count":1,"keyboard_layout":"English (US)",'
    + '"sticky_keys":{"enabled":true,"latched":["shift"],"locked":["ctrl"]},'
    + '"mouse_keys":{"enabled":true,"button":"right","held":["right"]},'
    + '"tablet_mode":true,"touch_present":true,"pointing":"touch","text_input_active":false}';
const stickyLine = '{"event":"sticky_keys","enabled":true,"latched":["shift"],"locked":["ctrl"]}';
const held = {enabled: true, latched: ["shift"], locked: ["ctrl"]};
const off = {enabled: false, latched: [], locked: []};

test("sticky keys is off until the compositor says otherwise", () => {
    assert.deepEqual(plain(facts.stickyOff()), off);
    assert.notEqual(facts.stickyOff(), facts.stickyOff(), "each caller gets its own copy");
    assert.notEqual(facts.stickyOff().latched, facts.stickyOff().latched);
});

test("the sticky keys event and the status member give the same reading", () => {
    assert.deepEqual(plain(facts.event(stickyLine)), {kind: "sticky", sticky: held});
    assert.deepEqual(plain(facts.stickyStatus(stickyStatusLine)), held);
    // The four input values of the same reply are read as before.
    assert.deepEqual(plain(facts.status(stickyStatusLine)), {kind: "facts", values: reading});
    assert.equal(JSON.stringify(facts.stickyStatus(stickyStatusLine)).includes("org.test"), false);
    // Enabled with nothing held, and the setting off.
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys","enabled":true,"latched":[],"locked":[]}')),
                     {kind: "sticky", sticky: {enabled: true, latched: [], locked: []}});
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys","enabled":false,"latched":[],"locked":[]}')),
                     {kind: "sticky", sticky: off});
    // Every modifier the compositor can name, in its order.
    const all = '["shift","ctrl","alt","super","altgr","meta","hyper"]';
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys","enabled":true,"latched":' + all + ',"locked":[]}').sticky.latched),
                     JSON.parse(all));
    assert.deepEqual(plain(facts.modifierNames), JSON.parse(all));
});

test("a compositor without the sticky keys member reads as off and still reports input", () => {
    assert.deepEqual(plain(facts.stickyStatus(statusLine)), off);
    assert.deepEqual(plain(facts.status(statusLine)), {kind: "facts", values: reading});
    for (const line of ['{"ok":true}', '{"ok":false,"error":"locked"}', "", "not json", "[]", "null", 7, null, undefined,
                        '{"ok":true,"sticky_keys":null}', '{"ok":true,"sticky_keys":[]}', '{"ok":true,"sticky_keys":true}',
                        '{"ok":true,"sticky_keys":"shift"}', '{"ok":true,"sticky_keys":{}}',
                        // Without `ok` it is not a status reply.
                        '{"sticky_keys":{"enabled":true,"latched":["shift"],"locked":[]}}',
                        // An event line is not a status reply either.
                        stickyLine])
        assert.deepEqual(plain(facts.stickyStatus(line)), off, String(line).slice(0, 60));
});

test("missing or unknown sticky keys fields mean off or not held", () => {
    // Without a true `enabled` nothing is held, whatever the lists say.
    for (const head of ['', '"enabled":false,', '"enabled":"true",', '"enabled":1,', '"enabled":null,'])
        assert.deepEqual(plain(facts.event('{"event":"sticky_keys",' + head + '"latched":["shift"],"locked":["ctrl"]}').sticky), off, head);
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys"}')), {kind: "sticky", sticky: off});
    // A missing or malformed list is an empty one.
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys","enabled":true}').sticky), {enabled: true, latched: [], locked: []});
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys","enabled":true,"latched":"shift","locked":{"0":"ctrl"}}').sticky),
                     {enabled: true, latched: [], locked: []});
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys","enabled":true,"latched":["shift"]}').sticky),
                     {enabled: true, latched: ["shift"], locked: []});
    // Unknown names, other types and repeats are dropped; the order is the compositor's.
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys","enabled":true,'
        + '"latched":["alt","fn","Shift","shift",7,null,["ctrl"],"shift","a","KEY_A"],"locked":["hyper","capslock","ctrl","ctrl"]}').sticky),
                     {enabled: true, latched: ["shift", "alt"], locked: ["ctrl", "hyper"]});
    // Locked wins over latched: a modifier is one or the other.
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys","enabled":true,"latched":["shift","alt"],"locked":["shift"]}').sticky),
                     {enabled: true, latched: ["alt"], locked: ["shift"]});
    // Members inherited from a prototype are not the compositor's.
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys","__proto__":{"enabled":true,"latched":["shift"]}}').sticky), off);
    // Anything else on the line is not kept.
    const extra = facts.event('{"event":"sticky_keys","enabled":true,"latched":["shift"],"locked":[],"key":"a","title":"secret"}');
    assert.deepEqual(Object.keys(plain(extra.sticky)).sort(), ["enabled", "latched", "locked"]);
    assert.equal(JSON.stringify(extra).includes("secret"), false);
});

test("sticky keys names on another event are not a sticky keys reading", () => {
    for (const line of ['{"event":"input","enabled":true,"latched":["shift"],"locked":[]}',
                        '{"event":"focus","enabled":true,"latched":["shift"],"locked":[]}',
                        '{"event":"STICKY_KEYS","enabled":true,"latched":["shift"]}',
                        '{"event":"sticky-keys","enabled":true,"latched":["shift"]}',
                        '{"enabled":true,"latched":["shift"],"locked":[]}'])
        assert.deepEqual(plain(facts.event(line)), {kind: "ignored"}, line);
    // And a sticky keys event says nothing about the four input values.
    assert.equal(Object.hasOwn(plain(facts.event(stickyLine)), "values"), false);
    assert.deepEqual(plain(facts.event('{"event":"sticky_keys","tablet_mode":true,"touch_present":true,"pointing":"touch","text_input_active":true}')),
                     {kind: "sticky", sticky: off});
});

test("sticky keys readings are checked and compare by value", () => {
    assert.deepEqual(plain(facts.sticky(held)), held);
    assert.notEqual(facts.sticky(held), held, "a checked copy, not the object handed in");
    for (const junk of [null, undefined, 7, "shift", [], true, {latched: ["shift"]}, {enabled: "yes", latched: ["shift"]}])
        assert.deepEqual(plain(facts.sticky(junk)), off, JSON.stringify(junk));
    assert.equal(facts.sameSticky(held, {enabled: true, latched: ["shift"], locked: ["ctrl"]}), true);
    assert.equal(facts.sameSticky(null, facts.stickyOff()), true);
    assert.equal(facts.sameSticky({enabled: false, latched: ["shift"]}, off), true, "nothing is held while it is off");
    for (const other of [off, {enabled: true, latched: [], locked: []}, {enabled: true, latched: ["shift"], locked: []},
                         {enabled: true, latched: ["ctrl"], locked: ["shift"]}, {enabled: true, latched: ["shift", "alt"], locked: ["ctrl"]}])
        assert.equal(facts.sameSticky(held, other), false, JSON.stringify(other));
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

test("the sticky keys names match the compositor's, and the reader follows one subscription", () => {
    const root = path.join(__dirname, "..");
    // The names and their order are the compositor's wire format (a11y_keys.rs).
    const keys = fs.readFileSync(path.join(root, "compositor/src/a11y_keys.rs"), "utf8");
    const names = /const MODIFIER_NAMES: \[&str; MODIFIERS\] = \[([^\]]+)\];/.exec(keys);
    assert.ok(names, "MODIFIER_NAMES");
    assert.deepEqual(JSON.parse("[" + names[1] + "]"), plain(facts.modifierNames));
    assert.match(keys, /"\\"enabled\\":\{\},\\"latched\\":\{\},\\"locked\\":\{\}"/);
    const ipc = fs.readFileSync(path.join(root, "compositor/src/ipc.rs"), "utf8");
    assert.ok(ipc.includes('{{\\"event\\":\\"sticky_keys\\",{}}}'), "the event name");
    assert.ok(ipc.includes('\\"sticky_keys\\":{{{}}},'), "the status member");
    const source = fs.readFileSync(path.join(root, "companion-shell/standalone/CompositorInputFacts.js"), "utf8");
    assert.ok(source.includes('value.event === "sticky_keys"'));
    assert.ok(source.includes('own(value, "sticky_keys")'));
    // The state object keeps the reading only while its subscription confirms it.
    const state = fs.readFileSync(path.join(root, "companion-shell/standalone/CompositorInputState.qml"), "utf8");
    assert.match(state, /property var sticky: Facts\.stickyOff\(\)/);
    assert.match(state, /record\.kind === "sticky" && subscribed\) \{\s+stickySeen = true;\s+adoptSticky\(record\.sticky\);/);
    assert.match(state, /if \(!stickySeen\) adoptSticky\(Facts\.stickyStatus\(line\)\);/);
    assert.equal(state.split("adoptSticky(Facts.stickyOff());").length - 1, 3, "retired, failed and unsupported");
    // Still the same two clients and no third.
    assert.equal(state.split("Process {").length - 1, 2);
});

// Mouse keys: the same two sources, read apart from everything else.
const mouseLine = '{"event":"mouse_keys","enabled":true,"button":"right","held":["right"]}';
const mouseHeld = {enabled: true, button: "right", held: ["right"]};
const mouseOff = {enabled: false, button: "left", held: []};

test("mouse keys are off until the compositor says otherwise", () => {
    assert.deepEqual(plain(facts.mouseOff()), mouseOff);
    assert.notEqual(facts.mouseOff(), facts.mouseOff(), "each caller gets its own copy");
    assert.notEqual(facts.mouseOff().held, facts.mouseOff().held);
    assert.deepEqual(plain(facts.buttonNames), ["left", "middle", "right"]);
});

test("the mouse keys event and the status member give the same reading", () => {
    assert.deepEqual(plain(facts.event(mouseLine)), {kind: "mouse", mouse: mouseHeld});
    assert.deepEqual(plain(facts.mouseStatus(stickyStatusLine)), mouseHeld);
    // The other readings of the same reply are read as before.
    assert.deepEqual(plain(facts.status(stickyStatusLine)), {kind: "facts", values: reading});
    assert.deepEqual(plain(facts.stickyStatus(stickyStatusLine)), held);
    assert.equal(JSON.stringify(facts.mouseStatus(stickyStatusLine)).includes("org.test"), false);
    assert.deepEqual(plain(facts.event('{"event":"mouse_keys","enabled":true,"button":"left","held":[]}')),
                     {kind: "mouse", mouse: {enabled: true, button: "left", held: []}});
    assert.deepEqual(plain(facts.event('{"event":"mouse_keys","enabled":false,"button":"left","held":[]}')),
                     {kind: "mouse", mouse: mouseOff});
    assert.deepEqual(plain(facts.event('{"event":"mouse_keys","enabled":true,"button":"middle","held":["left","middle","right"]}').mouse),
                     {enabled: true, button: "middle", held: ["left", "middle", "right"]});
});

test("a compositor without the mouse keys member reads as off and still reports the rest", () => {
    assert.deepEqual(plain(facts.mouseStatus(statusLine)), mouseOff);
    assert.deepEqual(plain(facts.status(statusLine)), {kind: "facts", values: reading});
    for (const line of ['{"ok":true}', '{"ok":false,"error":"locked"}', "", "not json", "[]", "null", 7, null, undefined,
                        '{"ok":true,"mouse_keys":null}', '{"ok":true,"mouse_keys":[]}', '{"ok":true,"mouse_keys":true}',
                        '{"ok":true,"mouse_keys":"left"}', '{"ok":true,"mouse_keys":{}}',
                        '{"mouse_keys":{"enabled":true,"button":"right","held":["right"]}}', mouseLine])
        assert.deepEqual(plain(facts.mouseStatus(line)), mouseOff, String(line).slice(0, 60));
});

test("missing or unknown mouse keys fields mean off, the left button or not held", () => {
    // Without a true `enabled` nothing is chosen or held, whatever the rest says.
    for (const head of ['', '"enabled":false,', '"enabled":"true",', '"enabled":1,', '"enabled":null,'])
        assert.deepEqual(plain(facts.event('{"event":"mouse_keys",' + head + '"button":"right","held":["left"]}').mouse), mouseOff, head);
    assert.deepEqual(plain(facts.event('{"event":"mouse_keys"}')), {kind: "mouse", mouse: mouseOff});
    // A missing or unknown button is the left one; a missing or malformed list is empty.
    assert.deepEqual(plain(facts.event('{"event":"mouse_keys","enabled":true}').mouse), {enabled: true, button: "left", held: []});
    for (const button of ['"wheel"', '"Right"', '7', 'null', '["right"]', '{"0":"right"}'])
        assert.deepEqual(plain(facts.event('{"event":"mouse_keys","enabled":true,"button":' + button + ',"held":"left"}').mouse),
                         {enabled: true, button: "left", held: []}, button);
    // Unknown names, other types and repeats are dropped; the order is the compositor's.
    assert.deepEqual(plain(facts.event('{"event":"mouse_keys","enabled":true,"button":"right",'
        + '"held":["right","side","Left","left",7,null,["middle"],"left","BTN_LEFT"]}').mouse),
                     {enabled: true, button: "right", held: ["left", "right"]});
    // Members inherited from a prototype are not the compositor's.
    assert.deepEqual(plain(facts.event('{"event":"mouse_keys","__proto__":{"enabled":true,"held":["left"]}}').mouse), mouseOff);
    // Anything else on the line is not kept.
    const extra = facts.event('{"event":"mouse_keys","enabled":true,"button":"left","held":["left"],"x":3,"title":"secret"}');
    assert.deepEqual(Object.keys(plain(extra.mouse)).sort(), ["button", "enabled", "held"]);
    assert.equal(JSON.stringify(extra).includes("secret"), false);
    // The same members on another event are not a mouse keys reading.
    for (const line of ['{"event":"input","enabled":true,"button":"right","held":["left"]}',
                        '{"event":"sticky_keys","enabled":true,"button":"right","held":["left"]}'])
        assert.notEqual(facts.event(line).kind, "mouse", line);
});

test("two mouse keys readings are the same when they say the same", () => {
    assert.equal(facts.sameMouse(mouseHeld, {enabled: true, button: "right", held: ["right"]}), true);
    assert.equal(facts.sameMouse(mouseOff, null), true);
    assert.equal(facts.sameMouse(mouseOff, {enabled: false, button: "right", held: ["left"]}), true, "off is off");
    assert.equal(facts.sameMouse(mouseHeld, {enabled: true, button: "left", held: ["right"]}), false);
    assert.equal(facts.sameMouse(mouseHeld, {enabled: true, button: "right", held: []}), false);
    assert.equal(facts.sameMouse(mouseHeld, mouseOff), false);
});

test("the reader keeps mouse keys the way it keeps sticky keys", () => {
    const state = fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/CompositorInputState.qml"), "utf8");
    assert.match(state, /property var mouse: Facts\.mouseOff\(\)\n/);
    assert.match(state, /\} else if \(record\.kind === "mouse" && subscribed\) \{\s+mouseSeen = true;\s+adoptMouse\(record\.mouse\);/);
    // An event of this subscription is newer than the status reply that is still on its way.
    assert.match(state, /if \(!mouseSeen\) adoptMouse\(Facts\.mouseStatus\(line\)\);/);
    assert.match(state, /stickySeen = false;\s+mouseSeen = false;\s+replied = false;/);
    // A held button nobody can confirm is not shown: retired, failed and unsupported.
    assert.equal(state.split("adoptMouse(Facts.mouseOff());").length - 1, 3);
    assert.equal(state.split("Process {").length - 1, 2, "still the same two clients");
});
