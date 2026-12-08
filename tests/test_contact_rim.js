// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const {contactRimPose: pose} = require("./qml_js_loader")("PointerPullLogic.js");
const close = (a,b) => assert.ok(Math.abs(a-b)<1e-12, a+" != "+b);

test("centre preserves the existing tactile lighting and rest has no rim", () => {
    for (const p of [0,0.1,0.5,1])
        for (const h of [0,0.25,1])
            for (const g of [0,0.6,1])
                for (const t of [0,0.45,1]) {
                    const v=pose(0.5,0.5,p,h,g,t);
                    close(v.topLight,0.45*g*h);
                    close(v.topShade,0.32*t*p);
                    close(v.bottomLight,0.42*g*p);
                    close(v.bottomShade,0.20*t*h);
                    for (const k of ["leftLight","leftShade","rightLight","rightShade"]) close(v[k],0);
                    assert.ok(Object.values(pose(0,1,0,0,g,t)).every(x=>x===0));
                }
});

test("side contact mirrors exactly, bottom pressure transfers light to the top", () => {
    for (let i=0;i<=100;i++)
        for (let j=0;j<=100;j++)
            for (const p of [0,0.1,0.5,1]) {
                const x=i/100,y=j/100;
                const a=pose(x,y,p,0,0.6,0.45), b=pose(1-x,y,p,0,0.6,0.45);
                close(a.leftLight,b.rightLight); close(a.leftShade,b.rightShade);
                close(a.rightLight,b.leftLight); close(a.rightShade,b.leftShade);
                close(a.topLight+a.bottomLight,0.42*0.6*p);
                close(a.topShade+a.bottomShade,0.32*0.45*p);
                assert.ok(Object.values(a).every(v=>Number.isFinite(v)&&v>=0&&v<=0.45));
                if (x<0.5 && p>0) assert.ok(a.leftShade>0 && a.rightLight>0);
                if (x>0.5 && p>0) assert.ok(a.rightShade>0 && a.leftLight>0);
            }
    const top=pose(0.5,0,1,0,1,1), bottom=pose(0.5,1,1,0,1,1);
    assert.ok(bottom.topLight>top.topLight && bottom.bottomShade>top.bottomShade);
    assert.ok(bottom.bottomLight<top.bottomLight && bottom.topShade<top.topShade);
});

test("invalid settings are bounded and disabled gloss/texture add no corresponding light", () => {
    for (const x of [-100,0,0.5,1,100,NaN,Infinity,undefined,"0.3"])
        for (const y of [-100,0,1,100,NaN,Infinity])
            for (const p of [-1,0,0.4,2,NaN,Infinity]) {
                const a=pose(x,y,p,0,1,1), b=pose(x,y,p,0,0,0);
                assert.ok(Object.values(a).every(v=>Number.isFinite(v)&&v>=0&&v<=0.45));
                assert.ok(Object.values(b).every(v=>v===0));
            }
    assert.deepEqual({...pose(NaN,Infinity,1,0,1,1)},{...pose(0.5,0.5,1,0,1,1)});
});
