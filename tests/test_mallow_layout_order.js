// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const Layout = require("./qml_js_loader")("mallow-kit/LayoutOrder.js");
const array = value => Array.from(value);

test("restores user order by known identity, not by index", () => {
    const defaults = Object.freeze(["list", "summary", "inspector", "new-tool", "summary"]);
    const saved = Object.freeze(["inspector", "retired", "list", "inspector", null, "__proto__"]);
    assert.deepEqual(array(Layout.resolve(defaults, saved)), ["inspector", "list", "summary", "new-tool"]);
    assert.deepEqual(array(Layout.resolve(defaults, {})), ["list", "summary", "inspector", "new-tool"]);
    assert.deepEqual(array(Layout.resolve(null, saved)), []);
    assert.deepEqual(defaults, ["list", "summary", "inspector", "new-tool", "summary"]);
    assert.deepEqual(saved, ["inspector", "retired", "list", "inspector", null, "__proto__"]);
});

test("drop lands beside the same stable block after removing the picked item", () => {
    const order = Object.freeze(["alerts", "files", "battery", "weather"]);
    assert.deepEqual(array(Layout.place(order, "alerts", "battery", true)),
        ["files", "battery", "alerts", "weather"]);
    assert.deepEqual(array(Layout.place(order, "weather", "files", false)),
        ["alerts", "weather", "files", "battery"]);
    assert.deepEqual(array(Layout.place(order, "files", "battery", false)), order);
    assert.deepEqual(array(Layout.place(order, "files", "alerts", true)), order);
});

test("a stale anchor, self-drop, or unfinished gesture leaves layout unchanged", () => {
    const order = Object.freeze(["files", "hidden", "weather"]);
    for (const [id, anchor, after] of [
        ["files", "files", true], ["weather", null, false], ["deleted", "weather", true],
        ["files", "weather", null], ["files", "weather", 1],
    ]) assert.deepEqual(array(Layout.place(order, id, anchor, after)), order);
    assert.deepEqual(array(Layout.place(null, "files", "weather", false)), []);
});

test("drop previews use measured row edges even when block heights differ", () => {
    const rows = [{id: "one", top: 50, height: 48}, {id: "two", top: 112, height: 120},
        {id: "three", top: 249, height: 64}];
    const target = y => {
        const edge = Layout.targetAt(rows, y, "one");
        return edge && [edge.anchor, edge.after, edge.edge];
    };
    assert.equal(target(75), null);
    assert.deepEqual(target(108), ["two", false, 112]);
    assert.deepEqual(target(171), ["two", false, 112]);
    assert.deepEqual(target(172), ["two", true, 232]);
    assert.deepEqual(target(237), ["two", true, 232]);
    assert.deepEqual(target(245), ["three", false, 249]);
    assert.equal(target(400), null);
    assert.equal(Layout.targetAt(rows, 0, "three"), null);
    const first = Layout.targetAt(rows, 50, "three");
    assert.deepEqual([first.anchor, first.after, first.edge], ["one", false, 50]);
    assert.equal(target(Infinity), null);
    const unavailable = [{id: "", top: 30, height: 48}, {id: "a", top: 100, height: 48}];
    assert.equal(Layout.targetAt(unavailable, 70, "b"), null);
    assert.equal(Layout.targetAt(unavailable, 80, "b"), null);
    const available = Layout.targetAt(unavailable, 95, "b");
    assert.deepEqual([available.anchor, available.after, available.edge], ["a", false, 100]);
    assert.equal(Layout.targetAt([{id: "one", top: 0, height: 0}], 40, "two"), null);
});
