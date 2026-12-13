// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const logic = require("./qml_js_loader")("standalone/AutoRotateLogic.js");
const plain = value => JSON.parse(JSON.stringify(value));
const line = value => JSON.stringify({version: 1, kind: "auto-rotate", ...value});

test("reads only the helper's own records", () => {
    assert.deepEqual(plain(logic.parseRecord(line({state: "watching"}))), {state: "watching"});
    assert.deepEqual(plain(logic.parseRecord(line({state: "rotated", output: "eDP-1", rotation: "90"}))),
        {state: "rotated", output: "eDP-1", rotation: "90"});
    assert.deepEqual(plain(logic.parseRecord(line({state: "skipped", reason: "several-outputs"}))),
        {state: "skipped", reason: "several-outputs"});
    for (const bad of ["", "{", "[]", "null", JSON.stringify({version: 2, kind: "auto-rotate", state: "locked"}),
        JSON.stringify({version: 1, kind: "idle-inhibit", state: "locked"}), line({state: "sleeping"}),
        line({state: "rotated", output: "eDP-1", rotation: "45"}), line({state: "rotated", output: "../x", rotation: "90"}),
        line({state: "skipped", reason: "because"}), line({state: "failed"}), "x".repeat(5000)])
        assert.equal(logic.parseRecord(bad), null, bad.slice(0, 60));
});

test("the tile appears only on a device with an accelerometer", () => {
    let view = logic.apply(null, null);
    assert.equal(logic.tileVisible(view), false);
    view = logic.apply(view, {state: "unavailable"});
    assert.equal(logic.tileVisible(view), false);
    view = logic.apply(view, {state: "locked"});
    assert.equal(logic.tileVisible(view), true);
    view = logic.apply(view, {state: "unavailable"});
    assert.equal(logic.tileVisible(view), false);
});

test("the status says why the screen did not turn", () => {
    const watching = logic.apply(null, {state: "watching"});
    assert.equal(logic.statusText(false, watching), "기기 방향을 따름");
    assert.equal(logic.statusText(true, watching), "현재 방향 고정");
    const docked = logic.apply(watching, {state: "skipped", reason: "several-outputs"});
    assert.equal(logic.statusText(false, docked), "외부 화면 연결 중에는 멈춤");
    // The lock wins over an older note.
    assert.equal(logic.statusText(true, docked), "현재 방향 고정");
    assert.equal(logic.statusText(false, logic.apply(docked, {state: "rotated", output: "eDP-1", rotation: "180"})),
        "기기 방향을 따름");
    assert.equal(logic.statusText(false, logic.apply(watching, {state: "failed", rotation: "90"})), "회전하지 못함");
    assert.equal(logic.statusText(false, logic.apply(watching, {state: "skipped", reason: "unmanaged"})),
        "이 세션에서는 회전 불가");
});

test("anything but an explicit unlock keeps the screen locked", () => {
    assert.equal(logic.command(false), "unlock\n");
    for (const value of [true, undefined, null, 0, "false"]) assert.equal(logic.command(value), "lock\n");
});
