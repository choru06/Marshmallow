// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const src=fs.readFileSync(path.join(__dirname,"../apps/native/qml/Marshmallow/Kit/MallowTabBar.qml"),"utf8");
const body=src.match(/    function allocate\([^]*?\n    \}/)[0];
const allocate=new Function(body+"\nreturn allocate")();
test("tab widths preserve label and minimum while distributing genuine spare space",()=>{
    for(const labels of [[],[10],[10,80],[48,80,150],[80,100,120,1000]])
    for(const width of [0,48,100,200,320,800,2000,NaN])
    for(const gap of [0,4,8])
    for(const target of [48,64]){
        const p=allocate(labels,width,gap,target);
        const total=labels.reduce((s,w)=>s+Math.max(w,target),0)+gap*Math.max(0,labels.length-1);
        assert.equal(p.naturalTotal,total);
        assert.equal(p.widths.length,labels.length);
        for(let i=0;i<labels.length;i++)assert.ok(p.widths[i]>=Math.max(labels[i],target));
        if(labels.length){
            const assigned=p.widths.reduce((s,w)=>s+w,0)+gap*(labels.length-1);
            assert.ok(Math.abs(assigned-Math.max(total,Number.isFinite(width)?width:0))<1e-8);
        }
    }
});
test("unequal labels fit exactly when there is sufficient space, no artificial overflow",()=>{
    assert.deepEqual(allocate([48,100],152,4,48),{naturalTotal:152,widths:[48,100]});
    assert.deepEqual(allocate([48,100],172,4,48),{naturalTotal:152,widths:[58,110]});
    assert.deepEqual(allocate([48,100],100,4,48),{naturalTotal:152,widths:[48,100]});
});
