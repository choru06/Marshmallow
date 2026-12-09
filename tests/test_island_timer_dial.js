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

test("progress paint stays finite, bounded and rounded even at tiny fills", () => {
    for (const w of [0, 1, 4, 8, 48, 180, NaN, Infinity, -1]) {
        for (const h of [0, 1, 4, 8, 16, NaN, Infinity, -1]) {
            for (const f of [NaN, Infinity, -1, 0, .001, .1, .5, .999, 1, 2]) {
                const p = dial.trackGeometry(w, h, f);
                const width = Number.isFinite(w) ? Math.max(0, w) : 0;
                const height = Number.isFinite(h) ? Math.max(0, h) : 0;
                const fraction = Number.isFinite(f) ? Math.max(0, Math.min(1, f)) : 0;
                assert.equal(p.width, width * fraction);
                assert.equal(p.radius, Math.min(p.width, height) / 2);
                assert.equal(p.highlightVisible, p.width >= 8 && height >= 6);
                assert.ok(p.highlightWidth >= 0 && p.highlightWidth <= p.width);
            }
        }
    }
});
