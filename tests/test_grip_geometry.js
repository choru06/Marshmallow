// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("GripGeometry.js");
test("grip preserves its capsule area through every bounded stretch", () => {
    const area = 44*5-(1-Math.PI/4)*25;
    for (let i=0;i<=1000;++i) {
        for (const stretch of [0,0.005,0.0175,0.035,0.1,0.16]) {
            const p=G.gripPose(i/1000,stretch);
            assert.ok(p.width>=44 && p.width<=64);
            assert.ok(p.height>0 && p.height<=5+1e-12);
            assert.ok(Math.abs(p.width*p.height-(1-Math.PI/4)*p.height*p.height-area)<1e-10);
            for (const direction of [-1,1]) {
                const y=G.gripY(48,p.height,direction,i/1000);
                assert.ok(y>=0 && y+p.height<=48);
            }
        }
    }
});
test("reduced motion and invalid parameters leave finite geometry", () => {
    const p=G.gripPose(Infinity,0.035);
    assert.equal(p.width,44);
    assert.ok(Math.abs(p.height-5)<1e-12);
    assert.equal(G.gripPose(1,0).width,44);
    assert.equal(G.gripPose(1,0.035).width,64);
    assert.equal(G.gripY(48,5,1,1),8);
    assert.equal(G.gripY(48,5,-1,1),35);
});

test("ready dots occupy a bounded span and disappear on insufficient space", () => {
    for (const width of [0, 20, 44, 48, 64, 80, 176, 320, Infinity, NaN]) {
        for (const progress of [0, .2, .5, 1]) {
            const bar = G.gripPose(progress, .035);
            for (const ready of [false, true]) {
                const p = G.detentPose(width, bar.width, ready);
                assert.equal(p.visible, ready && Number.isFinite(width) && width >= bar.width + 18);
                assert.equal(p.width, bar.width + 18);
                if (p.visible) assert.ok(p.width <= width);
            }
        }
    }
    assert.equal(G.detentPose(176, NaN, true).visible, false);
});
