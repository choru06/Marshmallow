// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const qml = fs.readFileSync(path.join(__dirname, "../companion-shell/SquircleSurface.qml"), "utf8");
const match = qml.match(/function safeStroke\(requested, w, h\) \{([\s\S]*?)\n\s*\}/);
const safe = match && new Function("requested", "w", "h", match[1]);
test("stroke cannot invert a collapsing silhouette", () => {
    assert.ok(safe);
    for (let w = 0; w <= 64; w++) for (let h = 0; h <= 64; h++) for (let t = -2; t <= 80; t += 2) {
        const v = safe(t,w,h);
        assert.ok(v >= 0 && v <= Math.min(w,h));
        assert.ok(w-v >= 0 && h-v >= 0);
    }
    assert.equal(safe(NaN,20,20),0);
    assert.equal(safe(Infinity,20,20),0);
    assert.equal(safe(2,NaN,20),0);
    assert.equal(safe(2,20,Infinity),0);
});
