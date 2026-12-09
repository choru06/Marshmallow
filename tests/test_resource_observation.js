// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname,"../apps/native/qml/ResourceGraph.qml"),"utf8");
const ctx=vm.createContext({});
vm.runInContext(qml.match(/    function barPose\([^]*?\n    }/)[0],ctx);
test("sixty physical slots never overlap or extend outside the plot",()=>{
    for(const w of [0,.1,1,24,59,60,61,120,360,NaN])
    for(const h of [0,.1,1,68,NaN])for(const count of [1,2,59,60]){
        let end=0;
        for(let i=0;i<count;i++){
            const p=ctx.barPose(w,h,count,i,25,100);
            const W=Number.isFinite(w)?w:0,H=Number.isFinite(h)?h:0;
            assert.ok(Object.values(p).filter(v=>typeof v==="number").every(Number.isFinite));
            assert.ok(p.x>=end-1e-9&&p.x+p.width<=W+1e-9&&p.y>=0&&p.y+p.height<=H+1e-9);
            end=p.x+p.width;
        }
    }
});
test("zero, full, fractional and invalid samples remain distinguishable",()=>{
    for(const maximum of [0,.5,1,100,1e12,1e308,NaN,Infinity])
    for(const value of [null,undefined,-1,0,.1,.5,1,25,100,1e12,1e308,NaN,Infinity,"0"]){
        const p=ctx.barPose(180,68,6,2,value,maximum);
        const known=Number.isFinite(value)&&value>=0&&Number.isFinite(maximum)&&maximum>0&&value<=maximum;
        assert.equal(p.known,known);
        assert.equal(p.zero,known&&value===0);
        if(known) assert.equal(p.height,Math.max(1,68*(value/maximum)));
        else assert.equal(p.height,0);
    }
    for(const count of [0,61,NaN]) assert.equal(ctx.barPose(180,68,count,0,1,100).known,false);
});
