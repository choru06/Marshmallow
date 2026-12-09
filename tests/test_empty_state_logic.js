// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const E = require("./qml_js_loader")("EmptyStateLogic.js");
test("short empty reading areas scroll and long viewports center without clipping", () => {
    for(const viewport of [0,48,180,320,720,1000,NaN])
        for(const content of [0,60,120,480,1200,NaN]){
            const v=Number.isFinite(viewport)?viewport:0,c=Number.isFinite(content)?content:0;
            const p=E.readingExtent(viewport,content);
            assert.equal(p.height,Math.max(v,c));
            assert.ok(p.top>=0);
            assert.ok(p.top+c<=p.height);
            if(c>v) assert.equal(p.top,0);
        }
});
test("decorative pose is bounded and respects independent spatial and fade policy", () => {
    for(let i=-100;i<=1100;i++)
        for(const spatial of [false,true])
            for(const fade of [false,true]){
                const p=E.decorationPose(i/1000,i/1000,spatial,fade,12);
                assert.ok(p.mascotScale>=0.9 && p.mascotScale<=1);
                assert.ok(p.mascotY>=-12&&p.mascotY<=0);
                assert.ok(p.messageY>=0&&p.messageY<=12);
                assert.ok(p.mascotOpacity>=0&&p.mascotOpacity<=1);
                assert.ok(p.messageOpacity>=0&&p.messageOpacity<=1);
                if(!spatial) { assert.equal(p.mascotScale,1); assert.equal(p.mascotY,0); assert.equal(p.messageY,0); }
                if(!fade) { assert.equal(p.mascotOpacity,1); assert.equal(p.messageOpacity,1); }
            }
});

test("compact empty guide fits the illustration and preserves the action's minimum", () => {
    for(const w of [0,1,32,48,60,76,80,100,124,200,420])
    for(const padding of [0,4,12,24,48,NaN])
    for(const action of [0,48]) {
        const p=E.layout(w,padding,action);
        assert.ok(p.padding>=0&&p.innerWidth>=0);
        assert.ok(p.innerWidth+2*p.padding<=w+1e-9);
        assert.ok(p.mascotWidth<=p.innerWidth&&p.mascotWidth<=76);
        assert.ok(Math.abs(p.mascotHeight*76-p.mascotWidth*60)<1e-9);
        if(w>=action) assert.ok(p.innerWidth>=action-1e-9);
    }
    assert.equal(E.layout(420,24,48).mascotWidth,76);
    assert.equal(E.layout(60,24,48).padding,6);
});
test("entry decoration never consumes the action's space or upper gutter", () => {
    for(let i=-20;i<=120;i++)
    for(const room of [0,2,4,12,24])
    for(const spatial of [false,true])
    for(const fade of [false,true]){
        const p=E.safePose(i/100,i/100,spatial,fade,12,room,room);
        assert.ok(p.mascotY>=-room&&p.mascotY<=0);
        assert.ok(p.messageY>=0&&p.messageY<=room);
        if(!spatial) {assert.equal(p.mascotY,0);assert.equal(p.messageY,0);}
    }
});
