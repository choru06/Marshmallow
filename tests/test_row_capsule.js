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

test("compressed switch tracks conserve their actual resting area in both directions", () => {
    for (const w of [0,1,4,8,12,20,32,48,52,80])
    for (const h of [0,1,4,8,16,24,32,48]) {
        const g=G.geometry(w,h,24);
        for (const checked of [false,true]) {
            const l=G.target(w,24,checked,false,h);
            const r=G.target(w,24,checked,true,h);
            assert.ok(Math.abs(l+r+g.diameter-w)<1e-9);
        }
        for (let i=-10;i<=110;i++) for (const stretch of [0,.035,.22,NaN]) {
            const x=i*w/100;
            const p=G.pose(x,w,24,stretch,h);
            const reverse=G.pose(w-g.diameter-x,w,24,stretch,h);
            assert.ok(Number.isFinite(p.width)&&Number.isFinite(p.height));
            assert.ok(p.x>=-1e-9&&p.x+p.width<=w+1e-9&&p.height<=h+1e-9);
            assert.ok(Math.abs(p.width*p.height-(1-Math.PI/4)*p.height*p.height-Math.PI*g.diameter*g.diameter/4)<1e-9);
            assert.ok(Math.abs(p.x+reverse.x+p.width-w)<1e-9);
        }
    }
});
test("normal track geometry is unchanged and invalid sizes collapse safely", () => {
    assert.equal(G.geometry(52,32,24).diameter,24);
    assert.equal(G.geometry(52,32,24).inset,4);
    assert.equal(G.pose(NaN,NaN,24,.035,32).width,0);
    assert.equal(G.pose(5,52,24,.035,NaN).height,0);
});

test("normalized spring phase survives resize and mirror without reinterpreting old pixels",()=>{
    for(const w of [0,1,4,8,12,20,32,48,52,80,140])
    for(const h of [0,1,4,8,16,24,32,48])
    for(const phase of [-1,-.1,0,.01,.25,.5,.75,.99,1,1.1,2,NaN,Infinity]) {
        const g=G.geometry(w,h,24);
        const travel=Math.max(0,w-g.diameter-2*g.inset);
        const p=Number.isFinite(phase)?Math.max(-1,Math.min(2,phase)):0;
        const x=G.position(w,24,phase,false,h);
        const mirrored=G.position(w,24,phase,true,h);
        assert.ok(Math.abs(x-(g.inset+travel*p))<1e-9);
        assert.ok(Math.abs(x+mirrored+g.diameter-w)<1e-9);
        const shape=G.pose(x,w,24,.035,h);
        assert.ok(shape.x>=-1e-9 && shape.x+shape.width<=w+1e-9);
        assert.ok(shape.height>=0 && shape.height<=h+1e-9);
        if(phase===0||phase===1)assert.equal(x,G.target(w,24,phase===1,false,h));
    }
    assert.equal(G.position(52,24,.25,false,32),9);
    assert.equal(G.position(80,24,.25,false,32),16);
    assert.equal(G.position(80,24,.25,true,32),40);
});
