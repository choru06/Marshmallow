// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml=fs.readFileSync(path.join(__dirname,"../companion-shell/ToolsPanel.qml"),"utf8");
const ctx=vm.createContext({});
for(const n of ["tabWidths","nextIndex","revealPosition"]){
    const m=qml.match(new RegExp("^( +)function "+n+"\\([^]*?\\n\\1}","m"));
    assert.ok(m,n);vm.runInContext(m[0],ctx);
}
test("each name gets its intrinsic width and only spare space is shared",()=>{
    for(const measured of [[],[0],[12,35,74],[35,80,140,22],[NaN,Infinity,-3]])
    for(const available of [0,56,160,320,1000,NaN])for(const gap of [0,4,8,NaN]){
        const result=ctx.tabWidths(measured,available,gap);
        const minimum=measured.map(w=>Math.max(56,Math.ceil(Number.isFinite(w)?Math.max(0,w):0)+28));
        const space=Number.isFinite(gap)?Math.max(0,gap):0;
        const minTotal=minimum.reduce((a,b)=>a+b,0)+Math.max(0,minimum.length-1)*space;
        assert.equal(result.length,minimum.length);
        for(let i=0;i<result.length;i++)assert.ok(result[i]>=minimum[i]);
        const total=result.reduce((a,b)=>a+b,0)+Math.max(0,result.length-1)*space;
        if(result.length)assert.ok(Math.abs(total-Math.max(minTotal,Number.isFinite(available)?available:0))<1e-7);
    }
});
test("physical arrows wrap in both layout directions",()=>{
    for(const count of [1,2,14])for(let index=0;index<count;index++)
    for(const d of [-1,1])for(const mirror of [false,true])
        assert.equal(ctx.nextIndex(index,d,count,mirror),(index+(mirror?-d:d)+count)%count);
    assert.equal(ctx.nextIndex(0,1,0,false),-1);
});
test("reveal contains full tab whenever possible and respects nonzero origin",()=>{
    for(const origin of [-120,0,120])for(const item of [56,88,150])
    for(const view of [0,40,56,100,160,400,1000])for(let col=0;col<14;col++)
    for(const p of [origin-100,origin,origin+80,origin+500,NaN]){
        const extent=14*item,left=origin+col*item;
        const next=ctx.revealPosition(p,origin,extent,view,left,item);
        assert.ok(next>=origin&&next<=origin+Math.max(0,extent-view));
        if(view>=item)assert.ok(next<=left+1e-8&&next+view>=left+item-1e-8);
    }
});
