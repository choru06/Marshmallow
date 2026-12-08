// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("RowCapsule.js");
test("capsule conserves area through rebound and stays inside the track", () => {
    for (const stretch of [0,0.005,0.035,0.08,0.22]) {
        for (let i=-100;i<=3100;++i) {
            const p=G.pose(i/100,52,24,stretch);
            assert.ok(p.width>=24 && p.height<=24+1e-10 && p.height>0);
            assert.ok(p.x>=2-1e-10 && p.x+p.width<=50+1e-10);
            assert.ok(Math.abs(p.width*p.height-(1-Math.PI/4)*p.height*p.height-Math.PI*144)<1e-10);
        }
    }
});
test("logical state and physical target agree in both directions", () => {
    for (const checked of [false,true]) for (const mirrored of [false,true])
        assert.equal(G.target(52,24,checked,mirrored),checked!==mirrored?24:4);
});
