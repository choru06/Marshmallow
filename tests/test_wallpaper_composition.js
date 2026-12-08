// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const composition = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/WallpaperComposition.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), composition);

test("dessert artwork stays in the lower right with a clear central workspace", () => {
    for (const [width, height] of [[1920,1080], [1080,1920], [3440,1440], [320,180], [180,320], [1,1], [7680,4320]]) {
        const p = composition.dessertBounds(width, height);
        assert.ok(p.width > 0 && p.height > 0);
        assert.ok(p.x >= width * 0.5 && p.y >= height * 0.5);
        assert.ok(p.x + p.width <= width && p.y + p.height <= height);
        assert.ok(p.width <= 720);
        assert.ok(Math.abs(p.height / p.width - 190 / 320) < 1e-10);
    }
});

test("invalid and transient empty geometries never create artwork", () => {
    for (const [w,h] of [[0,100], [100,0], [-1,100], [NaN,100], [100,Infinity]]) {
        const p = composition.dessertBounds(w,h);
        assert.equal(p.width, 0);
        assert.equal(p.height, 0);
        assert.equal(p.x, 0);
        assert.equal(p.y, 0);
    }
});
