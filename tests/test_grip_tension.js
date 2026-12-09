// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const G = require("./qml_js_loader")("GripGeometry.js");

test("hollow and filled grains follow only recognizer state and available band", () => {
    for(const width of [0,48,64,80,176,Infinity,NaN])
    for(const grip of [0,44,64,NaN])
    for(let bits=0;bits<16;bits++) {
        const [fits,active,waiting,ready]=Array.from({length:4},(_,i)=>!!(bits&(1<<i)));
        const p=G.detentFeedback(width,grip,fits,active,waiting,ready);
        const visible=Number.isFinite(width)&&Number.isFinite(grip)&&grip>0
            &&width>=grip+18&&fits&&active&&(waiting||ready);
        assert.equal(p.visible,visible);
        assert.equal(p.kind,visible?(ready?"ready":"waiting"):"");
        if(visible)assert.ok(p.width<=width);
    }
});
test("diffuse light fits the actual capsule and retires for low quality or tiny paint", () => {
    for(const width of [0,1,5,12,44,64,176,Infinity,NaN])
    for(const height of [0,1,2.9,3,3.5,5,12,Infinity,NaN])
    for(const progress of [-1,0,.2,.5,1,2,NaN])
    for(const gloss of [0,.1,.6,1,Infinity,NaN])
    for(const rich of [false,true]) {
        const p=G.gripOptics(width,height,progress,gloss,rich);
        const visible=rich&&Number.isFinite(width)&&Number.isFinite(height)
            &&height>=3&&width>=height+6&&Number.isFinite(gloss)&&gloss>0;
        assert.equal(p.visible,visible);
        if(visible) {
            assert.ok(p.x>=height/2 && p.x+p.width<=width-height/2);
            assert.ok(p.y>=0 && p.y+p.height<=height);
            assert.ok(p.opacity>0&&p.opacity<=.54);
        } else assert.equal(p.opacity,0);
    }
    const resting=G.gripOptics(44,5,0,.6,true);
    const stretched=G.gripOptics(64,3.4,1,.6,true);
    assert.ok(stretched.width>resting.width && stretched.height<resting.height);
});
