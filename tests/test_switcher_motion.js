// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const raw = fs.readFileSync(path.join(__dirname, "../data/kwin/tabbox/org.marshmallow.switcher/contents/ui/switcher-motion.js"), "utf8");
const api = new Function(raw.replace(/^\s*\.pragma library\s*$/m, "") + "\nreturn {duration,entryOpacity,thumbnailScale,markerScale};")();
test("KWin duration respects disabled animations and is capped", () => {
    for (const input of [0, -1, NaN, undefined, Infinity]) assert.equal(api.duration(input, 260), 0);
    assert.equal(api.duration(140, 260), 140);
    assert.equal(api.duration(2000, 260), 260);
});
test("entry and selection paint have exact bounded end states", () => {
    for (const [name, min] of [["entryOpacity", .72], ["thumbnailScale", .965], ["markerScale", .65]]) {
        let last = min;
        for (let i = -100; i <= 200; ++i) {
            const v = api[name](i / 100);
            assert.ok(v >= min - 1e-12 && v <= 1 + 1e-12);
            assert.ok(v >= last - 1e-12);
            last = v;
        }
        assert.equal(api[name](1), 1);
    }
});
