// SPDX-License-Identifier: MIT
// Display settings remembered per monitor: identity, ambiguity, the cap and
// when a remembered setting may be applied again.
const assert = require("node:assert/strict");
const test = require("node:test");
const load = require("./qml_js_loader");
const memory = load("standalone/DisplayMemoryLogic.js");
const schema = load("SettingsSchema.js");
const standalone = memory.Standalone;
const plain = value => JSON.parse(JSON.stringify(value));

const preview = outputs => standalone.displayPreviewRows({canApply: true, canChangeMode: true, canArrange: true,
    expectedState: "a".repeat(64), outputs: outputs});
const panel = {name: "eDP-1", scale: 1.5, rotation: "normal", make: "BOE", model: "0x0BCA",
    mode: "2256x1504@59.999001", modes: ["2256x1504@59.999001", "1920x1200@59.999001"], position: "0x0"};
const dell = {name: "DP-2", scale: 1, rotation: "normal", make: "Dell Inc.", model: "DELL U2720Q", serial: "ABC123",
    mode: "1920x1080@60.000000", modes: ["3840x2160@59.997002", "1920x1080@60.000000"], position: "1504x0"};

test("a monitor is known by make, model and serial, else by its connector and modes", () => {
    const [laptop, monitor] = preview([panel, dell]);
    assert.deepEqual(plain(memory.identity(monitor)), {make: "Dell Inc.", model: "DELL U2720Q", serial: "ABC123"});
    assert.deepEqual(plain(memory.identity(laptop)), {make: "BOE", model: "0x0BCA", connector: "eDP-1", modes: "4117aec3"});
    // The same serial on another connector is the same monitor.
    assert.equal(memory.rowKey({...monitor, name: "HDMI-A-1"}), memory.rowKey(monitor));
    // Without a serial, the connector and the advertised modes are part of it:
    // another monitor on the same connector (the Marshmallow compositor names
    // its backend, not the EDID, as make and model) is not mistaken for it.
    assert.notEqual(memory.rowKey({...laptop, name: "eDP-2"}), memory.rowKey(laptop));
    const placeholder = {...monitor, serial: "", make: "Marshmallow", model: "Native KMS GBM"};
    assert.notEqual(memory.rowKey({...placeholder, modes: ["2560x1440@59.951000"]}), memory.rowKey(placeholder));
    assert.equal(memory.rowKey({...placeholder}), memory.rowKey(placeholder));
    // A monitor that does not report make and model has no identity.
    for (const row of [{...monitor, make: ""}, {...monitor, model: ""}, {...monitor, make: "A\u202eB"}, null])
        assert.equal(memory.rowKey(row), "");
});

test("remembering stores the confirmed settings and the neighbour by identity", () => {
    const rows = preview([panel, {...dell, mode: "3840x2160@59.997002", scale: 2}]);
    const result = memory.remember([], rows, "DP-2");
    assert.equal(result.ok, true);
    assert.deepEqual(plain(result.entry), {make: "Dell Inc.", model: "DELL U2720Q", serial: "ABC123",
        mode: "3840x2160@59.997002", scale: 2, rotation: "normal",
        place: {side: "right", anchor: memory.rowKey(rows[0])}});
    assert.match(memory.rememberMessage(result), /기억했습니다/);
    // Remembering again replaces the entry and moves it to the front.
    const again = memory.remember(memory.remember(result.memory, rows, "eDP-1").memory, rows, "DP-2");
    assert.deepEqual(plain(again.memory.map(entry => entry.model)), ["DELL U2720Q", "0x0BCA"]);
    // A scale outside the shell's choices is left as it is on restore.
    assert.equal(memory.remember([], preview([{...dell, scale: 1.2}]), "DP-2").entry.scale, null);
});

test("two connected monitors with the same identity are neither remembered nor restored", () => {
    const twin = {...dell, name: "DP-3", position: "3424x0"};
    const rows = preview([panel, dell, twin]);
    const result = memory.remember([], rows, "DP-2");
    assert.deepEqual([result.ok, result.reason], [false, "ambiguous"]);
    assert.match(memory.rememberMessage(result), /둘 이상/);
    assert.deepEqual(plain(result.memory), []);
    const stored = memory.remember([], preview([panel, {...dell, scale: 2}]), "DP-2").memory;
    assert.deepEqual(memory.restorePlan(rows, stored, ["DP-2", "DP-3"]), []);
    assert.equal(memory.restoreFor(rows, stored, rows[1]).skip, "ambiguous");
    const unknown = memory.remember([], preview([{...dell, make: ""}]), "DP-2");
    assert.deepEqual([unknown.ok, unknown.reason], [false, "unknown"]);
    assert.match(memory.rememberMessage(unknown), /확인할 수 없어/);
});

test("the list keeps sixteen monitors, newest first, and drops what it cannot read", () => {
    let list = [];
    for (let index = 0; index < 20; index++)
        list = memory.remember(list, preview([{...dell, serial: "S" + index}]), "DP-2").memory;
    assert.equal(list.length, 16);
    assert.equal(list[0].serial, "S19");
    assert.equal(list[15].serial, "S4");
    const entry = list[0];
    const read = memory.normalizeMemory([entry, {...entry}, {...entry, serial: "", connector: ""}, {...entry, mode: "1080p"},
        {...entry, serial: "X", scale: 1.1}, {...entry, serial: "Y", rotation: "45"}, {...entry, serial: "Z", place: {side: "left", anchor: "x"}},
        "text", null, [], ...list]);
    assert.deepEqual(plain(read.map(item => item.serial)), plain(list.map(item => item.serial)));
    // Settings carry it, but never in a shared appearance profile.
    assert.deepEqual(plain(schema.normalize({displayMemory: [entry]}).displayMemory), [plain(entry)]);
    assert.equal(schema.normalize({}).displayMemoryEnabled, true);
    assert.equal(schema.normalize({displayMemoryEnabled: false}).displayMemoryEnabled, false);
    assert.equal(schema.normalize({displayMemoryEnabled: "no"}).displayMemoryEnabled, true);
    assert.equal(schema.normalize({displayMemory: Array(40).fill(entry)}).displayMemory.length, 1);
    assert.equal(schema.profileKeys.includes("displayMemory"), false);
    assert.equal(schema.profileKeys.includes("displayMemoryEnabled"), false);
    // Forgetting removes only that monitor.
    const forgotten = memory.forget(list, preview([{...dell, serial: "S19"}])[0]);
    assert.equal(forgotten.length, 15);
    assert.equal(forgotten.some(item => item.serial === "S19"), false);
    assert.equal(memory.entryFor(list, preview([{...dell, serial: "S7"}])[0]).serial, "S7");
    assert.equal(memory.entryFor(list, preview([{...dell, serial: "S99"}])[0]), null);
});

test("a monitor that appears gets its remembered settings only while they still fit", () => {
    // Confirmed earlier: 4K at 200 %, to the left of the laptop panel.
    const confirmed = preview([{...panel, position: "1920x0"}, {...dell, mode: "3840x2160@59.997002", scale: 2, position: "0x0"}]);
    const stored = memory.remember([], confirmed, "DP-2").memory;
    assert.equal(stored[0].place.side, "left");
    // It comes back at its default mode, to the right of the panel.
    const now = preview([panel, dell]);
    const [restore] = memory.restorePlan(now, stored, ["DP-2"]);
    assert.equal(restore.output, "DP-2");
    assert.deepEqual(plain(restore.args), ["--mode", "3840x2160@59.997002", "--scale", "2", "--place", "left:eDP-1"]);
    // Only monitors that appeared are touched.
    assert.deepEqual(memory.restorePlan(now, stored, ["eDP-1"]), []);
    // The mode must still be advertised.
    const fewer = preview([panel, {...dell, modes: ["1920x1080@60.000000", "1280x720@60.000000"]}]);
    assert.equal(memory.restoreFor(fewer, stored, fewer[1]).skip, "mode");
    // Already as remembered: nothing to do.
    assert.equal(memory.restoreFor(confirmed, stored, confirmed[1]).skip, "same");
    // Without the neighbour it was placed beside, its own settings still apply.
    const alone = preview([dell]);
    assert.deepEqual(plain(memory.restorePlan(alone, stored, ["DP-2"])[0].args), ["--mode", "3840x2160@59.997002", "--scale", "2"]);
    // A remembered place that is already true is not named again.
    const placed = preview([{...panel, position: "1920x0"}, {...dell, position: "0x0"}]);
    const turned = memory.remember([], preview([{...panel, position: "1920x0"}, {...dell, position: "0x0", rotation: "180"}]), "DP-2").memory;
    assert.equal(turned[0].place.side, "left");
    assert.deepEqual(plain(memory.restoreFor(placed, turned, placed[1]).args), ["--rotation", "180"]);
    // Nothing remembered.
    assert.equal(memory.restoreFor(now, [], now[1]).skip, "none");
});

test("a restore that would break the layout is not applied", () => {
    // Remembered beside a monitor that is gone; where it is now, the larger
    // remembered size would cover the other screen.
    const other = {name: "HDMI-A-1", scale: 1, rotation: "normal", make: "LG", model: "27UL850", serial: "Q1",
        mode: "1920x1080@60.000000", modes: ["1920x1080@60.000000"], position: "1920x0"};
    const first = {...dell, position: "0x0"};
    const stored = memory.normalizeMemory([{make: "Dell Inc.", model: "DELL U2720Q", serial: "ABC123",
        mode: "3840x2160@59.997002", scale: 1, rotation: "normal",
        place: {side: "below", anchor: JSON.stringify(["serial", "Gone", "Gone", "1"])}}]);
    const rows = preview([first, other]);
    assert.equal(memory.restoreFor(rows, stored, rows[0]).skip, "layout");
    // A position the shell cannot read for any screen withholds a restore.
    const unknown = standalone.displayPreviewRows({canApply: true, canChangeMode: true, canArrange: false,
        expectedState: "a".repeat(64), outputs: [first, other]});
    assert.equal(memory.restoreFor(unknown, stored, unknown[0]).skip, "layout");
});

test("only the helper's pending event for this very restore is accepted", () => {
    const rows = preview([dell]);
    const stored = memory.normalizeMemory([{make: "Dell Inc.", model: "DELL U2720Q", serial: "ABC123",
        mode: "3840x2160@59.997002", scale: 2, rotation: "90", place: null}]);
    const request = memory.restorePlan(rows, stored, ["DP-2"])[0];
    const event = {event: "pending", seconds: 15, restore: true, output: "DP-2", transform: "90", scale: 2, mode: "3840x2160@59.997002"};
    assert.equal(memory.pendingMatches(event, request), true);
    for (const wrong of [{...event, restore: undefined}, {...event, seconds: 14}, {...event, output: "DP-1"},
        {...event, transform: "normal"}, {...event, scale: 1}, {...event, mode: undefined}, {...event, place: "left:eDP-1"}])
        assert.equal(memory.pendingMatches(wrong, request), false, JSON.stringify(wrong));
});
