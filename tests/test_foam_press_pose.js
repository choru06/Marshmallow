// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const motion = require("./qml_js_loader")("motion.js");

test("foam press recovers its area instead of collapsing or inflating", () => {
    for (const mode of ["classic", "squish"]) {
        for (const stretch of [0, 0.001, 0.015, 0.035, 0.08, 0.16, 1, NaN]) {
            for (let i = -200; i <= 300; ++i) {
                for (const hover of [0, 0.5, 1]) {
                    const p = motion.pressResponsePose(mode, stretch, i / 100, hover);
                    assert.ok(p.scaleX >= 0.84 && p.scaleX <= 1.16);
                    assert.ok(p.scaleY >= 0.84 && p.scaleY <= 1.16);
                    const area = p.scaleX * p.scaleY;
                    assert.ok(area >= 0.9616 - 1e-12 && area <= 1.019 + 1e-12);
                    assert.equal(p.rotation, 0);
                    assert.equal(p.lift, 0);
                    if (hover === 0 && i <= 0)
                        assert.ok(Math.abs(area - 1) < 1e-12);
                }
            }
        }
    }
});

test("both foam responses visibly follow a signed spring through neutral", () => {
    for (const mode of ["classic", "squish"]) {
        const down = motion.pressResponsePose(mode, 0.035, 1, 0);
        const rest = motion.pressResponsePose(mode, 0.035, 0, 0);
        const rebound = motion.pressResponsePose(mode, 0.035, -0.2, 0);
        assert.ok(down.scaleX > 1 && down.scaleY < 1);
        assert.equal(rest.scaleX, 1);
        assert.equal(rest.scaleY, 1);
        assert.ok(rebound.scaleX < 1 && rebound.scaleY > 1);
        for (const sign of [-1, 1]) {
            const near = motion.pressResponsePose(mode, 0.035, sign * 1e-6, 0);
            assert.ok(Math.abs(near.scaleX - 1) < 1e-6);
            assert.ok(Math.abs(near.scaleY - 1) < 1e-6);
        }
    }
});

test("hover yields to pressure, zero stretch is still, malformed inputs are safe", () => {
    for (const mode of ["classic", "squish", "lift", "tilt", "unknown"]) {
        for (const pressure of [-2, -0.2, 0, 1, 3, NaN, Infinity, null]) {
            const still = motion.pressResponsePose(mode, 0, pressure, 1);
            assert.equal(still.scaleX, 1);
            assert.equal(still.scaleY, 1);
            assert.ok(still.rotation === 0 && still.lift === 0);
        }
        const invalid = motion.pressResponsePose(mode, NaN, Infinity, NaN);
        assert.equal(invalid.scaleX, 1);
        assert.equal(invalid.scaleY, 1);
    }
    const calm = motion.pressResponsePose("squish", 0.035, 0, 1);
    assert.ok(calm.scaleX > 1 && calm.scaleX === calm.scaleY);
    const a = motion.pressResponsePose("squish", 0.035, 1, 0);
    const b = motion.pressResponsePose("squish", 0.035, 1, 1);
    assert.equal(a.scaleX, b.scaleX);
    assert.equal(a.scaleY, b.scaleY);
});
