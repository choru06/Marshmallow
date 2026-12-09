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


test("checkpoint capture indexes a large workspace topology once and preserves ambiguity",()=>{
    const rows=Array.from({length:128},(_,i)=>ws("niri:"+(i+1),"DP-"+(i%2+1)));
    const windows=Array.from({length:16},(_,i)=>({...a,id:"niri:"+(1000+i),workspaceRef:rows[i].id}));
    const snapshot={...first,windows,workspaces:rows};
    const expected=logic.capture(snapshot);
    let reads=0;
    const measured={...snapshot,workspaces:rows.map(row=>({...row,get id(){reads++;return row.id;}}))};
    assert.deepEqual(plain(logic.capture(measured)),plain(expected));
    assert.ok(reads<=rows.length+3*windows.length, "workspace identity reads: "+reads);
    const duplicate={...snapshot,workspaces:rows.concat([rows[0]])};
    assert.deepEqual(plain(logic.capture(duplicate).entries),plain(expected.entries.slice(1)));
    const noApp={...snapshot,windows:windows.map(row=>({...row,appId:""})),workspaces:measured.workspaces};
    reads=0;
    assert.equal(logic.capture(noApp),null);
    assert.equal(reads,0);
});

test("restore queue freezes the original sources without changing saved checkpoints",()=>{
    const p=logic.capture(first);
    const third=ws("niri:3","DP-2");
    const changed={...first,workspaces:[...first.workspaces,third],
        windows:[{...a,workspaceRef:b.workspaceRef},{...b,workspaceRef:a.workspaceRef}]};
    const queue=logic.restoreQueue(p,changed);
    assert.deepEqual(plain(queue),plain([{...p.entries[0],sourceWorkspaceRef:b.workspaceRef,sourceOutput:"DP-2"},
        {...p.entries[1],sourceWorkspaceRef:a.workspaceRef,sourceOutput:"DP-1"}]));
    assert.equal(p.entries[0].sourceWorkspaceRef,undefined);
    assert.equal(logic.restoreStep(queue[0],changed),"move");
    const external={...changed,windows:[{...a,workspaceRef:third.id},changed.windows[1]]};
    assert.equal(logic.restoreStep(queue[0],external),"stale");
    const done={...changed,windows:[a,changed.windows[1]]};
    assert.equal(logic.restoreStep(queue[0],done),"done");
    assert.equal(logic.restoreStep(queue[1],done),"move");
});
test("queued moves fail closed for ambiguous sources, targets and replaced windows",()=>{
    const p=logic.capture(first);
    const changed={...first,windows:[{...a,workspaceRef:b.workspaceRef},b]};
    const entry=logic.restoreQueue(p,changed)[0];
    assert.equal(logic.restoreStep(entry,{...changed,windows:[...changed.windows,{...a,appId:"other"}]}),"stale");
    assert.equal(logic.restoreStep(entry,{...changed,workspaces:[...changed.workspaces,changed.workspaces[1]]}),"stale");
    assert.equal(logic.restoreStep(entry,{...changed,workspaces:[...changed.workspaces,changed.workspaces[0]]}),"stale");
    assert.equal(logic.restoreStep(entry,{...changed,windows:[{...changed.windows[0],appId:"other"},b]}),"stale");
    assert.equal(logic.restoreStep(entry,{...changed,workspaces:[{...first.workspaces[0],output:"DP-9"},first.workspaces[1]]}),"stale");
});

test("queued source output is frozen, while arrival at the destination is sufficient",()=>{
    const p=logic.capture(first);
    const third=ws("niri:3","DP-3");
    const initial={...first,workspaces:[...first.workspaces,third],windows:[{...a,workspaceRef:third.id},b]};
    const step=logic.restoreQueue(p,initial)[0];
    assert.equal(step.sourceOutput,"DP-3");
    const changed={...initial,workspaces:[...first.workspaces,ws(third.id,"DP-4")]};
    assert.equal(logic.restoreStep(step,changed),"stale");
    assert.equal(logic.restoreStep(step,{...changed,windows:[a,b]}),"done");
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

test("observed arrival retires the source for queued and pending moves",()=>{
    const p=logic.capture(first);
    const swapped={...first,windows:[{...a,workspaceRef:b.workspaceRef},{...b,workspaceRef:a.workspaceRef}]};
    const queue=logic.restoreQueue(p,swapped);
    assert.equal(logic.observeRestoreQueue(queue,swapped),queue);
    const partial={...swapped,windows:[swapped.windows[0],b]};
    const observed=logic.observeRestoreQueue(queue,partial);
    assert.equal(observed[0],queue[0]);
    assert.equal(observed[1].arrived,true);
    assert.equal(queue[1].arrived,undefined);
    assert.equal(logic.observeRestoreQueue(observed,partial),observed);
    assert.equal(logic.observeRestoreQueue(observed,swapped),null);
    const pending=logic.observeRestoreEntry(queue[0],first);
    assert.equal(pending.arrived,true);
    assert.equal(logic.observeRestoreEntry(pending,swapped),null);
});

test("restore observation scans each identity once for pending plus queued windows",()=>{
    const workspaces=Array.from({length:128},(_,i)=>ws("niri:"+i,"DP-"+(i%3)));
    const windows=Array.from({length:16},(_,i)=>({id:"w"+i,appId:"app",workspaceRef:workspaces[i].id}));
    const saved={...first,workspaces,windows};
    const current={...saved,windows:windows.map((row,i)=>({...row,workspaceRef:workspaces[i+32].id}))};
    const entries=logic.restoreQueue(logic.capture(saved),current);
    let windowReads=0,workspaceReads=0;
    const measured={...current,windows:current.windows.map(row=>({...row,get id(){windowReads++;return row.id;}})),
        workspaces:workspaces.map(row=>({...row,get id(){workspaceReads++;return row.id;}}))};
    const remaining=entries.slice(1);
    const result=logic.observeRestoreTransaction(remaining,entries[0],measured);
    assert.equal(result.remaining,remaining);
    assert.equal(result.pending,entries[0]);
    assert.equal(windowReads,16);
    assert.equal(workspaceReads,128);
});
test("indexed restore transaction matches sequential observation including ambiguous and retired targets",()=>{
    let seed=0x34933;
    const rand=n=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)>>>8)%n;
    const spaces=Array.from({length:20},(_,i)=>ws("niri:"+i,"DP-"+(i%3)));
    const windows=Array.from({length:16},(_,i)=>({id:"w"+i,appId:"app"+(i%2),workspaceRef:spaces[i].id}));
    const saved={...first,workspaces:spaces,windows};
    const moved={...saved,windows:windows.map(row=>({...row,workspaceRef:spaces[19].id}))};
    const queue=logic.restoreQueue(logic.capture(saved),moved);
    for(let trial=0;trial<2000;trial++){
        const n=1+rand(16);
        const entries=queue.slice(0,n).map(entry=>rand(5)===0?{...entry,arrived:true}:entry);
        const current={...moved,workspaces:spaces.slice(),windows:moved.windows.map((row,i)=>rand(3)===0?windows[i]:row)};
        const chosen=rand(16);
        switch(rand(7)){
        case 1:current.windows.push(current.windows[chosen]);break;
        case 2:current.windows.splice(chosen,1);break;
        case 3:current.windows[chosen]={...current.windows[chosen],appId:"replaced"};break;
        case 4:current.workspaces.push(current.workspaces[chosen]);break;
        case 5:current.workspaces[chosen]={...current.workspaces[chosen],output:"unplugged"};break;
        case 6:current.windows[chosen]={...current.windows[chosen],workspaceRef:spaces[18].id};break;
        }
        const pending=rand(2)?entries[0]:null;
        const remaining=pending?entries.slice(1):entries;
        const expected=remaining.map(entry=>logic.observeRestoreEntry(entry,current));
        const pendingExpected=pending?logic.observeRestoreEntry(pending,current):null;
        const next=logic.observeRestoreTransaction(remaining,pending,current);
        if(expected.includes(null)||(pending&&!pendingExpected)) assert.equal(next,null);
        else {
            assert.deepEqual(plain(next),plain({remaining:expected,pending:pendingExpected}));
            if(expected.every((entry,i)=>entry===remaining[i])) assert.equal(next.remaining,remaining);
            if(pendingExpected===pending) assert.equal(next.pending,pending);
        }
    }
});
