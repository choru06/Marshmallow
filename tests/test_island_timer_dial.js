// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const dial = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/IslandTimerDial.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), dial);
const plain = value => JSON.parse(JSON.stringify(value));

test("timer dial uses actual elapsed fraction and distinguishes pause", () => {
    for (const fraction of [0, 0.01, 0.25, 0.5, 0.75, 0.99, 1]) {
        for (const paused of [false, true]) {
            assert.deepEqual(plain(dial.pose("timer", fraction, paused)),
                {fraction, sweep: fraction * 360, paused});
        }
    }
});

test("invalid readings fall back to the original icon instead of inventing progress", () => {
    for (const progress of [undefined, null, NaN, Infinity, -Infinity, -0.01, 1.01, "0.5"]) {
        assert.equal(dial.pose("timer", progress, false), null);
    }
});

test("other primary activities and completed timers retain their existing glyphs", () => {
    for (const kind of ["", "finished", "media", "volume", "notice", null]) {
        assert.equal(dial.pose(kind, 0.5, false), null);
    }
});
