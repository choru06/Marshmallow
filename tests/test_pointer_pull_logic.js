// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const pull = require("./qml_js_loader")("PointerPullLogic.js");
const norm = p => Math.hypot(p.x,p.y);

test("fresh contact retains the original rubber-band curve", () => {
    for (const limit of [0,0.1,1,3,6])
        for (const dx of [-1000,-30,-1,0,1,30,1000])
            for (const dy of [-1000,-30,-1,0,1,30,1000]) {
                const expected = limit / (14 + Math.hypot(dx,dy));
                const p = pull.followOffset(0,0,dx,dy,limit);
                assert.ok(Math.abs(p.x-dx*expected) < 1e-9);
                assert.ok(Math.abs(p.y-dy*expected) < 1e-9);
            }
});

test("recontact preserves its anchor and stays inside the displacement budget", () => {
    for (const limit of [0,0.1,1,3,6])
        for (let angle=0;angle<360;angle+=15)
            for (const fraction of [-1.3,-0.5,0,0.4,1,1.3]) {
                const radians = angle*Math.PI/180;
                const anchor=pull.boundedOffset(limit*Math.cos(radians)*fraction,limit*Math.sin(radians)*fraction,limit);
                const start=pull.followOffset(anchor.x,anchor.y,0,0,limit);
                assert.ok(Math.hypot(start.x-anchor.x,start.y-anchor.y)<1e-9);
                for (let direction=0;direction<360;direction+=30)
                    for (const distance of [0.001,1,14,100,10000]) {
                        const a=direction*Math.PI/180;
                        const pose=pull.followOffset(anchor.x,anchor.y,distance*Math.cos(a),distance*Math.sin(a),limit);
                        assert.ok(norm(pose)<=limit+1e-9);
                        if(distance===0.001) assert.ok(Math.hypot(pose.x-anchor.x,pose.y-anchor.y)<0.001);
                    }
            }
});

test("invalid coordinates, zero budget and over-limit release are safe", () => {
    for (const limit of [NaN,Infinity,-1,0]) {
        assert.deepEqual({...pull.boundedOffset(100,100,limit)},{x:0,y:0});
        assert.deepEqual({...pull.followOffset(100,100,100,100,limit)},{x:0,y:0});
    }
    assert.deepEqual({...pull.boundedOffset(NaN,1,6)},{x:0,y:0});
    assert.deepEqual({...pull.followOffset(2,1,Infinity,0,6)},{x:2,y:1});
    assert.ok(Math.abs(norm(pull.boundedOffset(20,-20,6))-6)<1e-9);
});

test("retired contact cannot acquire a lock until both release observations arrive",()=>{
    for (const contact of [false,true]) for (const observed of [false,true]){
        const retired=pull.holdState(false,false,contact,observed);
        assert.deepEqual({...retired},{retired:contact||observed,intent:"release"});
        const recovered=pull.holdState(retired.retired,true,contact,observed);
        assert.equal(recovered.intent,"release");
        if(retired.retired){
            assert.equal(pull.holdState(true,true,true,false).intent,"release");
            assert.equal(pull.holdState(true,true,false,true).intent,"release");
        }
    }
    const released=pull.holdState(true,true,false,false);
    assert.deepEqual({...released},{retired:false,intent:"release"});
    assert.deepEqual({...pull.holdState(released.retired,true,true,false)},{retired:false,intent:"acquire"});
    assert.equal(pull.holdState(false,true,false,true).intent,"keep");
});
