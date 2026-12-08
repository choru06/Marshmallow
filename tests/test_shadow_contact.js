// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const test = require('node:test');
const lighting = require('./qml_js_loader')('ShadowLighting.js');

function bands(depth, strength, reserved) {
    const padding = lighting.paddingFor(reserved);
    const values = lighting.elevationValues(depth, strength, padding);
    return {padding, values, poses: Array.from({length:9}, (_, i) =>
        lighting.bandGeometry(200, 100, 16, padding, values, i))};
}
function weightShare(poses, first, last) {
    const weights = poses.map(p => -Math.log1p(-p.opacity));
    return weights.slice(first, last + 1).reduce((a,b) => a+b, 0) / weights.reduce((a,b) => a+b, 0);
}

test('contact core is stronger near the surface and the floating penumbra is broader', () => {
    const pressed = bands(0.25,1,1).poses;
    const rest = bands(0.55,1,1).poses;
    const panel = bands(1,1,1).poses;
    assert.ok(weightShare(pressed,0,2) > weightShare(rest,0,2));
    assert.ok(weightShare(rest,0,2) > weightShare(panel,0,2));
    assert.ok(weightShare(pressed,0,2) - weightShare(panel,0,2) > 0.18);
    assert.ok(weightShare(panel,5,8) > weightShare(pressed,5,8));
});

test('all nine bands retain the elevation opacity budget and reserved geometry', () => {
    for (const reserved of [0,0.25,0.55,1,1.5]) {
        for (let step=0; step<=150; step++) {
            for (const strength of [0,0.35,1]) {
                const {padding,values,poses} = bands(step/100,strength,reserved);
                const composed = 1-poses.reduce((a,p) => a*(1-p.opacity),1);
                assert.ok(Math.abs(composed-values.opacity)<1e-12);
                for (const p of poses) {
                    assert.ok(p.opacity>=0 && p.opacity<=1);
                    assert.ok(p.x>=0 && p.y>=0 && p.x+p.width<=200+2*padding+1e-9);
                    assert.ok(p.y+p.height<=100+2*padding+1e-9);
                }
            }
        }
    }
});

test('depth changes are continuous at elevation knots and all invalid inputs are bounded', () => {
    for (const knot of [0.25,0.55,1]) {
        const before = bands(knot-0.00001,1,1).poses;
        const after = bands(knot+0.00001,1,1).poses;
        before.forEach((p,i) => assert.ok(Math.abs(p.opacity-after[i].opacity)<0.0001));
    }
    for (const depth of [NaN,Infinity,-1,0]) {
        assert.ok(bands(depth,1,1).poses.every(p=>p.opacity===0));
    }
    assert.ok(bands(1,0,1).poses.every(p=>p.opacity===0));
});
