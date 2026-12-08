// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const qml = fs.readFileSync(path.join(__dirname, "../companion-shell/AdjustRow.qml"), "utf8");
const match = qml.match(/function foamScale\(pressure, stretch\) \{([\s\S]*?)\n\s*\}/);
const scale = match && new Function("pressure", "stretch", match[1]);
test("foam deformation conserves projected area and fits the fixed handle", () => {
    assert.ok(scale);
    for (let p = -300; p <= 300; ++p) {
        for (let s = 0; s <= 160; ++s) {
            const x = scale(p / 100, s / 1000);
            assert.ok(x >= 0.95 && x <= 1.2);
            assert.ok(22 * x <= 28 && 22 / x <= 28);
            assert.ok(Math.abs(x * (1 / x) - 1) < 1e-12);
        }
    }
    assert.equal(scale(0, 0.16), 1);
    assert.equal(scale(1, 0), 1);
    assert.equal(scale(NaN, 0.16), 1);
    assert.equal(scale(1, Infinity), 1);
    assert.ok(scale(1, 0.035) > 1);
    assert.ok(scale(-0.2, 0.035) < 1);
});
test("input geometry is independent of the deformation and uses logical RTL fill", () => {
    assert.match(qml, /width: Math.max\(0, Math.min\(28, slider.availableWidth\)\)/);
    assert.match(qml, /x: slider.visualPosition \* Math.max\(0, slider.availableWidth - width\)/);
    assert.match(qml, /width: slider.position \* parent.width/);
    assert.match(qml, /x: slider.mirrored \? parent.width - width : 0/);
    assert.match(qml, /xScale: handlePlane.scaleX/);
    assert.match(qml, /yScale: handlePlane.scaleY/);
});
