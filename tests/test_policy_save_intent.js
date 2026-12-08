// SPDX-License-Identifier: MIT
const test=require("node:test");
const assert=require("node:assert/strict");
const P=require("./qml_js_loader")("PolicySaveIntent.js");
test("policy actions preserve object identity and both observed and intended values",()=>{
    const a={},b={};
    for(const policy of [a,b])
        for(const saved of [false,true,0,5,10,30])
            for(const target of [false,true,0,5,10,30])
                for(const allowed of [false,true]){
                    const base={policy,saved,target,allowed};
                    assert.equal(P.sameIntent(base,{...base}),allowed);
                    assert.equal(P.sameIntent(base,{...base,policy:policy===a?b:a}),false);
                    assert.equal(P.sameIntent(base,{...base,saved:"changed"}),false);
                    assert.equal(P.sameIntent(base,{...base,target:"changed"}),false);
                    assert.equal(P.sameIntent(base,{...base,allowed:false}),false);
                }
});
test("a rejected save is never confirmation even if the value happens to match",()=>{
    for(const accepted of [true,false,undefined])
        for(const observed of [false,true,0,5,10,30])
            for(const target of [false,true,0,5,10,30])
                assert.equal(P.saveOutcome(accepted,observed,target),accepted===true&&observed===target);
});
