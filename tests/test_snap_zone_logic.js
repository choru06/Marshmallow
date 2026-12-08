// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const {test}=require("node:test");
const logic=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../companion-shell/SnapZoneLogic.js"),"utf8").replace(/^\.pragma library\s*/m,""),logic);
const plain=x=>JSON.parse(JSON.stringify(x));
test("draw clamps reverse drags and rejects degenerate geometry",()=>{
    assert.deepEqual(plain(logic.point(-50,250,200,100)),[0,10000]);
    assert.deepEqual(plain(logic.dragBounds([8000,9000],[2000,1000])),[2000,1000,8000,9000]);
    assert.equal(logic.dragBounds([0,0],[0,5000]),null);
    assert.equal(logic.point(0,0,0,100),null);
});
test("edits are immutable and enforce names, geometry and count",()=>{
    const rows=logic.put([],-1,"zone1",[0,0,7000,10000]);
    assert.equal(logic.nextName(rows),"zone2");
    assert.equal(logic.put(rows,-1,"zone1",[0,0,10000,10000]),null);
    assert.equal(logic.put(rows,0,"bad name",[0,0,10000,10000]),null);
    assert.equal(logic.put(rows,0,"zone1",[0,0,0,10000]),null);
    assert.equal(logic.put(rows,0,"zone1",[0,0,10000,null]),null);
    const next=logic.put(rows,0,"main",[100,100,8000,9000]);
    assert.equal(rows[0].name,"zone1");
    assert.equal(next[0].name,"main");
    assert.equal(logic.remove(next,0).length,0);
    const full=Array.from({length:32},(_,i)=>({name:"zone"+(i+1),bounds:[0,0,10000,10000]}));
    assert.equal(logic.nextName(full),"");
    assert.equal(logic.put(full,-1,"extra",[0,0,10000,10000]),null);
});
test("percent parser is exact and never coerces blank or invalid input",()=>{
    for(const [s,n] of [["0",0],["100",10000],["33.33",3333],["0.01",1],["7.5",750]]) assert.equal(logic.percent(s),n);
    for(const s of ["","-1","100.01","1e1","0.001","NaN","2,5"]) assert.equal(logic.percent(s),null);
});

test("presets are valid independent copies and cover the unit rectangle",()=>{
    for(const id of ["creative","development","everyday"]) {
        const rows=logic.preset(id);
        assert.equal(logic.validRows(rows),true);
        assert.equal(rows.reduce((sum,r)=>sum+(r.bounds[2]-r.bounds[0])*(r.bounds[3]-r.bounds[1]),0),100000000);
        rows[0].bounds[2]=1;
        assert.equal(logic.preset(id)[0].bounds[2]>1,true);
    }
    assert.equal(logic.preset("unknown"),null);
});
test("slot status validation rejects stale shape and malformed revisions",()=>{
    const slots=["creative","development","everyday"].map(id=>({id,revision:"missing",count:0}));
    assert.equal(logic.validSlots(slots),true);
    assert.equal(logic.validSlots([{...slots[0],revision:"a".repeat(64),count:32},...slots.slice(1)]),true);
    assert.equal(logic.validSlots([{...slots[0],revision:null},...slots.slice(1)]),true);
    assert.equal(logic.validSlots(slots.slice(1)),false);
    assert.equal(logic.validSlots([{...slots[0],revision:"bad"},...slots.slice(1)]),false);
    assert.equal(logic.validSlots([{...slots[0],count:1},...slots.slice(1)]),false);
});
