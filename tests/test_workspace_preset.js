// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const {test}=require("node:test");
const logic=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/WorkspacePresetLogic.js"),"utf8").replace(/^\s*\.pragma library\s*$/m,""),logic);
const ws=(id,output)=>({id,output});
const a={id:"niri:100",appId:"blender",workspaceRef:"niri:18446744073709551615"};
const b={id:"niri:101",appId:"blender",workspaceRef:"niri:2"};
const first={backend:"niri",sessionEpoch:3,capabilities:["workspace-list","window-move-workspace-ref"],workspaces:[ws(a.workspaceRef,"DP-1"),ws(b.workspaceRef,"DP-2")],windows:[a,b]};
const plain=x=>JSON.parse(JSON.stringify(x));
test("captures opaque IDs and restores only changed saved windows",()=>{
    const p=logic.capture(first);
    assert.equal(p.entries.length,2);
    assert.equal(p.entries[0].workspaceRef,a.workspaceRef);
    assert.equal(p.entries[1].id,b.id);
    assert.deepEqual(plain(logic.plan(p,first)),[]);
    const changed={...first,windows:[{...a,workspaceRef:b.workspaceRef},{...b,workspaceRef:a.workspaceRef},{id:"new",appId:"other",workspaceRef:b.workspaceRef}]};
    assert.deepEqual(plain(logic.plan(p,changed)),plain(p.entries));
});
test("rejects unsupported, ambiguous and oversize checkpoints",()=>{
    for(const s of [null,{...first,sessionEpoch:0},{...first,backend:"kwin"},{...first,capabilities:["workspace-list"]},{...first,windows:[]},{...first,windows:[a,a]},{...first,windows:Array.from({length:17},(_,i)=>({...a,id:"niri:"+i}))}]) assert.equal(logic.capture(s),null);
    assert.equal(logic.capture({...first,windows:[a,{...b,workspaceRef:"missing"}]}).entries.length,1);
});
test("invalidates vanished targets, changed application, output or epoch",()=>{
    const p=logic.capture(first);
    for(const s of [null,{...first,sessionEpoch:4},{...first,windows:[a]},{...first,windows:[a,{...b,appId:"other"}]},{...first,windows:[a,{...b,workspaceRef:null}]},{...first,workspaces:[first.workspaces[0]]},{...first,workspaces:[first.workspaces[0],ws(b.workspaceRef,"DP-3")]},{...first,capabilities:[]}]) assert.equal(logic.plan(p,s),null);
});
test("checks actual observed destination, not dispatch acceptance",()=>{
    const p=logic.capture(first);
    assert.equal(logic.observed(p.entries[0],{...first,windows:[{...a,workspaceRef:b.workspaceRef},b]}),false);
    assert.equal(logic.observed(p.entries[0],first),true);
    assert.equal(logic.observed(p.entries[0],{...first,windows:[{...a,appId:"other"},b]}),false);
});

test("three slots retain independent checkpoints and reject invalid slot indices",()=>{
    const one=logic.capture(first);
    const changed={...first,windows:[{...a,workspaceRef:b.workspaceRef},b]};
    const two=logic.capture(changed);
    const empty=[null,null,null];
    const saved=logic.replaceSlot(logic.replaceSlot(empty,0,one),1,two);
    assert.deepEqual(plain(empty),[null,null,null]);
    assert.deepEqual(plain(saved),plain([one,two,null]));
    assert.deepEqual(plain(logic.plan(saved[0],changed)),plain([one.entries[0]]));
    assert.deepEqual(plain(logic.plan(saved[1],changed)),[]);
    for(const index of [-1,3,0.5,"1",null]) assert.equal(logic.replaceSlot(saved,index,null),saved);
    assert.deepEqual(plain(logic.replaceSlot(saved,0,null)),plain([null,two,null]));
    assert.equal(saved[0],one);
});
test("only invalid checkpoints are cleared, including unselected slots",()=>{
    const one=logic.capture(first);
    const two=logic.capture({...first,windows:[a]});
    const saved=[one,two,null];
    assert.equal(logic.retainSlots(saved,first),saved);
    const after={...first,windows:[a]};
    const retained=logic.retainSlots(saved,after);
    assert.deepEqual(plain(retained),plain([null,two,null]));
    assert.equal(logic.retainSlots(retained,first),retained,"a vanished ID never resurrects a checkpoint");
    assert.deepEqual(plain(logic.retainSlots(saved,{...first,sessionEpoch:4})),[null,null,null]);
    assert.deepEqual(plain(logic.retainSlots(saved,null)),[null,null,null]);
});
test("slot summary reports saved and changed window counts without altering checkpoint",()=>{
    const one=logic.capture(first);
    const changed={...first,windows:[{...a,workspaceRef:b.workspaceRef},b]};
    assert.deepEqual(plain(logic.slotSummary(one,changed)),{saved:2,changed:1});
    assert.deepEqual(plain(logic.slotSummary(one,first)),{saved:2,changed:0});
    assert.deepEqual(plain(logic.slotSummary(null,first)),{saved:0,changed:0});
    assert.deepEqual(plain(logic.slotSummary(one,{...first,windows:[a]})),{saved:2,changed:null});
    assert.deepEqual(plain(logic.plan(one,first)),[]);
});

test("retaining three checkpoints reads each identity only once per snapshot",()=>{
    const windows=Array.from({length:16},(_,i)=>({...a,id:"niri:"+i,workspaceRef:a.workspaceRef}));
    const snapshot={...first,windows};
    const p=logic.capture(snapshot);
    const saved=[p,p,p];
    let windowReads=0,workspaceReads=0;
    const measured={...snapshot,windows:windows.map(row=>({...row,get id(){windowReads++;return row.id;}})),
        workspaces:snapshot.workspaces.map(row=>({...row,get id(){workspaceReads++;return row.id;}}))};
    assert.equal(logic.retainSlots(saved,measured),saved);
    assert.equal(windowReads,windows.length);
    assert.equal(workspaceReads,snapshot.workspaces.length);
    windowReads=workspaceReads=0;
    assert.equal(logic.retainSlots([null,null,null],measured).length,3);
    assert.equal(windowReads+workspaceReads,0);
});

test("indexed validation never accepts duplicate identities or stale observations",()=>{
    const p=logic.capture(first), onlyA=logic.capture({...first,windows:[a]});
    const saved=[p,onlyA,p];
    const duplicateB={...first,windows:[a,b,b]};
    assert.deepEqual(plain(logic.retainSlots(saved,duplicateB)),plain([null,onlyA,null]));
    const duplicateDestination={...first,workspaces:[...first.workspaces,first.workspaces[1]]};
    assert.deepEqual(plain(logic.retainSlots(saved,duplicateDestination)),plain([null,onlyA,null]));
    const duplicateSource={...first,windows:[{...a,workspaceRef:b.workspaceRef},b],workspaces:duplicateDestination.workspaces};
    assert.equal(logic.plan(onlyA,duplicateSource),null);
    const large={...p,entries:[...p.entries,...p.entries]};
    assert.equal(logic.plan(large,duplicateSource),null);
    assert.equal(logic.plan(large,duplicateDestination),null);
    assert.deepEqual(plain(logic.plan(large,first)),[]);
    assert.deepEqual(plain(logic.plan(onlyA,first)),[]);
    assert.equal(logic.plan(onlyA,{...first,windows:[b]}),null);
    assert.deepEqual(plain(logic.plan(onlyA,first)),[]);
});


test("named checkpoints keep identities, reject stale edits and reset to defaults",()=>{
    const original=logic.capture(first);
    const slots=[original,null,null];
    const named=logic.renameSlot(slots,0,original,"  3D 작업 🎨  ");
    assert.equal(named[0].name,"3D 작업 🎨");
    assert.equal(named[0].entries,original.entries);
    assert.equal(logic.slotLabel(named[0],0),"배치 1 · 3D 작업 🎨 · 창 2개");
    assert.equal(logic.slotLabel(null,1),"배치 2 · 비어 있음");
    assert.equal(logic.slotName(original),"");
    assert.equal(logic.renameSlot(named,0,original,"stale"),named);
    assert.equal(logic.renameSlot(named,1,null,"empty"),named);
    assert.equal(logic.renameSlot(named,0,named[0],"3D 작업 🎨"),named);
    assert.equal(logic.slotName(logic.renameSlot(named,0,named[0]," ")[0]),"");
    assert.deepEqual(plain(logic.plan(named[0],first)),[]);
    assert.deepEqual(plain(logic.retainSlots(named,null)),[null,null,null]);
});
test("name validation bounds input and rejects controls and bidi overrides",()=>{
    assert.equal(logic.normalizedName("한글 작업"),"한글 작업");
    assert.equal(logic.normalizedName("x".repeat(32)),"x".repeat(32));
    for (const value of [null,3,"x".repeat(33),"x\ny","x\u202ey","x\u0000y","x\u2028y","x\u2066y"])
        assert.equal(logic.normalizedName(value),null);
});
