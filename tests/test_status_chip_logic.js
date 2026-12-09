// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const S = require("./qml_js_loader")("StatusChipLogic.js");
test("only a live visible saving state may run the ambient clock", () => {
    for(const status of ["","saving","applied","failed","unknown"])
        for(const active of [false,true])
            for(const presentation of [false,true])
                for(const ambient of [false,true])
                    for(const high of [false,true])
                        assert.equal(S.animateSaving(status,active,presentation,ambient,high),
                            status==="saving"&&active&&presentation&&ambient&&!high);
    assert.equal(S.kind("unknown"),"");
    assert.equal(S.kind("failed"),"failed");
});
test("three bead poses conserve area and remain bounded across the loop seam", () => {
    for(let i=-3000;i<=6000;i++)
        for(const index of [0,1,2]){
            const p=S.beadPose(i/1000,index,0.25,3,true);
            assert.ok(p.xScale>=0.8&&p.xScale<=1);
            assert.ok(p.yScale>=1&&p.yScale<=1.25);
            assert.ok(p.lift>=0&&p.lift<=3);
            assert.ok(Math.abs(p.xScale*p.yScale-1)<1e-12);
            const next=S.beadPose(i/1000+3,index,0.25,3,true);
            assert.ok(Math.abs(next.lift-p.lift)<1e-10);
        }
    const rest=S.beadPose(0.5,0,0.25,3,false);
    assert.equal(rest.xScale,1); assert.equal(rest.yScale,1); assert.equal(rest.lift,0);
});

test("success receipt expires only after a presented reading window",()=>{
    for(const status of ["","saving","applied","failed"])for(const rested of [true,false])for(const visible of [true,false])for(const ms of [-1,0,1,2400,NaN,Infinity])
        assert.equal(S.shouldRest(status,rested,visible,ms,true),status==="applied"&&!rested&&visible&&Number.isFinite(ms)&&ms>0);
});

test("the reading window never starts on a partially entered or nudging receipt",()=>{
    for(const status of ["","saving","applied","failed"])
    for(const rested of [false,true]) for(const presented of [false,true])
    for(const ms of [1,50,2400,NaN]) for(const settled of [false,true,undefined])
        assert.equal(S.shouldRest(status,rested,presented,ms,settled),
            status==="applied"&&!rested&&presented&&Number.isFinite(ms)&&ms>0&&settled===true);
});
