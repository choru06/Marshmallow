// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("ArtworkGeometry.js");
test("cover and overshooting arrival remain inside rounded tile at any supported size",()=>{
    for (const w of [0.5,1,8,16,32,48,64,100,200])
    for (const h of [0.5,1,8,16,32,48,64,100,200])
    for (const radius of [0,4,14,24,100])
    for (const rawScale of [0,0.96,0.99,1,1.2,NaN])
    for (const rawShift of [-10,0,1,3,12,NaN]) {
        const frame=G.frame(w,h,radius), scale=G.scale(rawScale), shift=G.shift(rawShift,frame.shift);
        const r=Math.min(radius,w/2,h/2);
        const dx=(w-2*frame.inset)*scale/2, dy=(h-2*frame.inset)*scale/2;
        assert.ok(dx>0 && dy>0);
        for (const x of [w/2-dx,w/2+dx]) for (const y of [h/2-dy+shift,h/2+dy+shift]) {
            assert.ok(x>=-1e-9 && x<=w+1e-9 && y>=-1e-9 && y<=h+1e-9);
            assert.ok(Math.hypot(Math.max(0,r-x,x-w+r),Math.max(0,r-y,y-h+r))<=r+1e-9);
        }
    }
});
test("normal size retains its six-pixel inset and invalid or hidden geometry does not request artwork",()=>{
    assert.equal(G.frame(64,64,14).inset,6);
    for (const width of [0,-1,NaN,Infinity]) {
        assert.equal(G.frame(width,64,14).inset,0);
        assert.equal(G.presentation(true,true,width,64),false);
    }
    assert.equal(G.presentation(true,false,64,64),false);
    assert.equal(G.presentation(false,true,64,64),false);
    assert.equal(G.presentation(true,true,64,64),true);
});
