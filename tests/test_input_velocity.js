// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/gesture.js"),"utf8");
const G = new Function(source.replace(/^\.pragma library\s*/,"") + "\nreturn {actionVelocitySample,commitDirection};")();

test("same-tick movement preserves measured momentum but never invents it", () => {
    for (const sign of [-1, 1]) {
        const speed = G.actionVelocitySample(0, sign * 32, 16);
        assert.equal(speed, sign * 2000);
        assert.equal(G.actionVelocitySample(speed, sign, 0), speed);
        assert.equal(G.commitDirection(sign * 33, speed, 0, 88, 28, 650), sign);
        assert.equal(G.actionVelocitySample(0, sign * 100, 0), 0);
        assert.equal(G.actionVelocitySample(speed, -sign, 0), 0);
        assert.equal(G.commitDirection(sign * 31, 0, 0, 88, 28, 650), 0);
    }
});

test("clock discontinuities, invalid samples and stale velocity cannot generate a flick", () => {
    for (const elapsed of [-1, 151, NaN, Infinity]) {
        assert.equal(G.actionVelocitySample(2000, 30, elapsed), 0);
    }
    for (const delta of [0, NaN, Infinity, -Infinity]) {
        assert.equal(G.actionVelocitySample(2000, delta, 16), 0);
    }
    assert.equal(G.actionVelocitySample(NaN, 20, 0), 0);
    assert.equal(G.actionVelocitySample(2000, -8, 16), -500);
});

test("deterministic mirrored sample bursts cannot commit on an unmeasured reversal", () => {
    let cases = 0;
    for (const sign of [-1, 1]) for (let distance = 28; distance < 88; distance++)
        for (let elapsed = 8; elapsed <= 40; elapsed++)
            for (let burst = 1; burst <= 4; burst++) {
                const speed = G.actionVelocitySample(0, sign * distance, elapsed);
                const continued = G.actionVelocitySample(speed, sign * burst, 0);
                assert.equal(continued, speed);
                const reversed = G.actionVelocitySample(continued, -sign * burst, 0);
                assert.equal(reversed, 0);
                assert.equal(G.commitDirection(sign * distance, reversed, 0, 88, 28, 650), 0);
                cases++;
            }
    assert.equal(cases, 15840);
});
