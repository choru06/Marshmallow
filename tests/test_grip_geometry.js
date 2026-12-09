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

test("a released grip retains the measured instruction band until its recovery completes", () => {
    for (const direction of [-1, 1])
    for (const [height, hint] of [[48,36],[48,39],[80,70],[24,13],[80,13]]) {
        const pose = G.gripPose(.8, .035);
        const held = G.gripLayout(176,height,pose,direction,1,hint,true);
        const released = G.gripLayout(176,height,pose,direction,1,hint,false);
        assert.equal(released.hintVisible,false);
        for (const key of ["width","height","y"]) assert.ok(Math.abs(held[key]-released[key]) < 1e-9);
        let previous = released;
        for(let i=99;i>=0;i--) {
            const p=G.gripLayout(176,height,pose,direction,i/100,hint,false);
            assert.ok(p.y>=0 && p.y+p.height<=height+1e-9);
            assert.ok(Math.abs(p.y-previous.y)<3);
            assert.ok(Math.abs(p.width-previous.width)<64);
            previous=p;
        }
        const rest=G.gripLayout(176,height,pose,direction,0,hint,false);
        assert.equal(rest.y,G.gripY(height,pose.height,direction,0));
        assert.equal(rest.width,pose.width);
        assert.equal(rest.height,pose.height);
    }
});

test("release reservation clamps overshoot and disappears on hidden presentation", () => {
    const pose=G.gripPose(1,.035);
    const at=(phase,active,presented)=>G.gripLayout(176,48,pose,1,phase,38,active,presented);
    assert.equal(JSON.stringify(at(1.3,false,true)),JSON.stringify(at(1,false,true)));
    assert.equal(JSON.stringify(at(-.1,false,true)),JSON.stringify(at(0,false,true)));
    const hidden=at(1,true,false);
    assert.equal(hidden.hintVisible,false);
    assert.equal(hidden.y,G.gripY(48,pose.height,1,0));
    assert.equal(hidden.width,pose.width);
});
