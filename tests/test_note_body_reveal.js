// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml=fs.readFileSync(path.join(__dirname,"../apps/native/qml/Notes.qml"),"utf8");
const ctx=vm.createContext({});
vm.runInContext(qml.match(/    function bodyRevealY\([^]*?\n    }/)[0],ctx);
test("reading reveal is bounded and preserves already visible matches",()=>{
    for(const origin of [-30,0,80])for(const viewport of [0,1,40,100,300])
    for(const extent of [0,80,200,600])for(const current of [origin-50,origin,origin+80,origin+400,NaN])
    for(const top of [origin,origin+10,origin+50,origin+250,NaN])for(const span of [0,12,80,200]){
        const bottom=top+span, margin=12;
        const next=ctx.bodyRevealY(current,origin,extent,viewport,top,bottom,margin);
        const high=origin+Math.max(0,extent-viewport);
        assert.ok(Number.isFinite(next)&&next>=origin&&next<=high);
        if(viewport>0&&Number.isFinite(top)&&top>=origin&&bottom<=origin+extent&&span<=viewport-2*Math.min(12,viewport/4)){
            assert.ok(next<=top+1e-9&&next+viewport>=bottom-1e-9);
            if(current>=origin&&current<=high&&top>=current+Math.min(12,viewport/4)
                &&bottom<=current+viewport-Math.min(12,viewport/4))assert.equal(next,current);
        }
    }
});
test("oversized match reveals its leading line rather than oscillating",()=>{
    assert.equal(ctx.bodyRevealY(200,0,1000,100,400,620,12),388);
    assert.equal(ctx.bodyRevealY(388,0,1000,100,400,620,12),388);
    assert.equal(ctx.bodyRevealY(200,0,1000,100,220,250,12),200);
});
