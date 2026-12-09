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

test("paint bands fit constrained handles and never cover large gesture instructions",()=>{
    for (const width of [0,1,12,32,48,64,176])
    for (const height of [0,1,8,16,24,48,80,120])
    for (const hint of [0,13,24,32,48,100])
    for (const direction of [-1,1]) for (const active of [false,true])
    for (const progress of [0,0.25,0.5,1]) {
        const pose=G.gripPose(progress,0.035);
        const p=G.gripLayout(width,height,pose,direction,progress,hint,active);
        assert.ok(p.width>=0 && p.width<=width+1e-9);
        assert.ok(p.height>=0 && p.y>=0 && p.y+p.height<=height+1e-9);
        if (p.hintVisible) {
            assert.ok(p.hintY>=0 && p.hintY+hint<=height);
            assert.ok(direction>0?p.y+p.height<=p.hintY:p.y>=p.hintY+hint);
        }
        if (p.dotsFit) assert.ok(p.y+p.height/2>=2.5 && p.y+p.height/2<=height-2.5);
        if (width>=pose.width && height>hint+11)
            assert.ok(Math.abs(p.width*p.height-(1-Math.PI/4)*p.height*p.height
                -(44*5-(1-Math.PI/4)*25))<1e-9);
    }
});

test("narrow grip keeps a scaled foam area and the stable hint slot fits large text", () => {
    for (const width of [0,1,12,40,44,48,64,176])
    for (const height of [0,1,3,5,48,100])
    for(let i=0;i<=100;i++) {
        const p=G.gripPose(i/100,.035,width,height);
        const factor=Math.min(1,width/44,height/5);
        assert.ok(p.width>=0 && p.width<=width+1e-9);
        assert.ok(p.height>=0 && p.height<=height+1e-9);
        assert.ok(Math.abs(p.width*p.height-(1-Math.PI/4)*p.height*p.height
            -(44*5-(1-Math.PI/4)*25)*factor*factor)<1e-9);
    }
    for(const textHeight of [1,13,20,32,48,64,100])
    for(const direction of [-1,1]) {
        const height=G.requiredHeight(textHeight);
        const y=G.gripY(height,5,direction,1);
        const hint=G.hintPose(height,textHeight,y,5,direction);
        assert.ok(height>=48 && hint.fits);
        assert.ok(hint.y>=0 && hint.y+textHeight<=height);
    }
    assert.equal(G.hintPose(48,40,8,5,1).fits,false);
    assert.equal(G.gripPose(1,.035,NaN,48).width,0);
});
