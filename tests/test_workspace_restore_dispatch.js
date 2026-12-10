// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const Logic=require("./qml_js_loader")("standalone/WorkspacePresetLogic.js");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/WorkspacePresetState.qml"),"utf8");
function fixture(){
    const workspaces=[1,2,3].map(i=>({id:"niri:"+i,output:"DP-"+i}));
    const snapshot=(workspaceRef)=>({backend:"niri",sessionEpoch:1,capabilities:["workspace-list","window-move-workspace-ref"],
        windows:[{id:"niri:11",appId:"blender",workspaceRef}],workspaces});
    const saved=Logic.capture(snapshot("niri:1")),live=snapshot("niri:2"),requests=[];
    const backend={snapshot:live,actionBusy:false,moveToWorkspace(...args){requests.push(args);return true}};
    const s={Logic,backend,busy:true,restoreGeneration:1,remaining:Logic.restoreQueue(saved,live),
        preset:saved,slots:[saved,null,null],selectedSlot:0,pendingEntry:null,pendingOwner:null,
        acknowledged:false,confirmed:0,total:1,message:"",dispatchGate:{advancing:false,finishing:false,candidate:null,starting:null,observing:false},
        observationDeadline:{running:false,stop(){this.running=false},restart(){this.running=true}},
        scheduled:[],Qt:{callLater(callback){s.scheduled.push(callback)}}};
    const names=["publicationBusy","startCurrent","restore","finish","stop","invalidate","checkSnapshot","scheduleAdvance","advance","dispatchCurrent","abortDispatch","advanceOwned","observe"];
    if (source.includes("    function acknowledge(")) names.push("acknowledge","ownsPending");
    const funcs=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"};}")(s));
    const oldAck=source.match(/function onActionFinished\(owner,verb,ok,message\) \{([\s\S]*?)\n        \}/)[1];
    const acknowledge=(owner,ok=true)=>s.acknowledge ? s.acknowledge(owner,"move-workspace-ref",ok,"")
        : new Function("state","owner","verb","ok","message",oldAck)(s,owner,"move-workspace-ref",ok,"");
    return {s,backend,live,snapshot,requests,acknowledge};
}
function intercept(s,key,onSet){
    let value=s[key];Object.defineProperty(s,key,{get:()=>value,set:v=>{value=v;onSet(v);}});
}
test("stop during any move publication prevents a stale backend call",()=>{
    for(const key of ["remaining","pendingEntry","pendingOwner","acknowledged"]){
        const {s,requests}=fixture();let armed=true;
        intercept(s,key,()=>{if(armed){armed=false;s.stop();}});
        s.advance();
        assert.equal(requests.length,0,key);
        assert.equal(s.busy,false,key);
        assert.equal(s.pendingEntry,null,key);
        assert.equal(s.pendingOwner,null,key);
    }
});
test("transient source or session replacement during dequeue retires the command",()=>{
    for(const type of ["source","epoch","arrival"]){
        const {s,backend,live,snapshot,requests}=fixture();let armed=true;
        intercept(s,"remaining",()=>{if(armed){armed=false;
            backend.snapshot=type==="source"?snapshot("niri:3"):type==="arrival"?snapshot("niri:1"):{...live,sessionEpoch:2};
            s.checkSnapshot();backend.snapshot=live;s.checkSnapshot();
        }});
        s.advance();assert.equal(requests.length,0,type);assert.equal(s.busy,false);
    }
});
test("uninterrupted move retains exact expected source and owner",()=>{
    const {s,requests}=fixture();s.advance();
    assert.equal(requests.length,1);
    assert.equal(requests[0][0],"niri:11");assert.equal(requests[0][1],"niri:1");
    assert.equal(requests[0][2],s.pendingOwner);
    assert.deepEqual(requests[0][3],{appId:"blender",from:"niri:2",fromOutput:"DP-2",output:"DP-1",sessionEpoch:1});
    s.advance();assert.equal(requests.length,1);
});

test("initial restore publication rejects reentry and cancellation before busy is visible",()=>{
    for(const key of ["restoreGeneration","remaining","confirmed","total","busy","message"]){
        const {s,requests}=fixture();s.busy=false;s.remaining=[];s.canRestore=true;
        let armed=true,nested=null;
        intercept(s,key,()=>{if(armed){armed=false;nested=s.restore();s.stop();}});
        assert.equal(s.restore(),true,key);
        assert.equal(nested,false,key);
        assert.equal(requests.length,0,key);
        assert.equal(s.busy,false,key);
        assert.deepEqual(s.remaining,[]);
        assert.equal(s.pendingOwner,null);
        assert.equal(s.dispatchGate.starting,null);
        assert.equal(s.restore(),true);
        assert.equal(requests.length,1);
    }
});
test("initial restore cannot revive a transient source change",()=>{
    const {s,backend,live,snapshot,requests}=fixture();s.busy=false;s.remaining=[];s.canRestore=true;
    let armed=true;
    intercept(s,"remaining",()=>{if(armed){armed=false;
        backend.snapshot=snapshot("niri:3");s.checkSnapshot();
        backend.snapshot=live;s.checkSnapshot();
    }});
    assert.equal(s.restore(),true);
    assert.equal(requests.length,0);
    assert.equal(s.busy,false);
    assert.deepEqual(s.remaining,[]);
});

test("cancellation during arrival publication cannot report progress or schedule the next move",()=>{
    for(const key of ["pendingEntry","pendingOwner","acknowledged","confirmed","message"]){
        const {s,backend,snapshot}=fixture();s.advance();
        s.acknowledged=true;backend.snapshot=snapshot("niri:1");
        let armed=true;
        intercept(s,key,()=>{if(armed){armed=false;s.stop();}});
        s.observe();
        assert.equal(s.busy,false,key);
        assert.ok(s.message.includes("중단"),key);
        assert.equal(s.scheduled.length,0,key);
        assert.equal(s.pendingOwner,null,key);
    }
});
test("arrival notification cannot admit a replacement restore while retiring the old move",()=>{
    const {s,backend,live,snapshot,requests}=fixture();s.advance();
    s.acknowledged=true;backend.snapshot=snapshot("niri:1");s.canRestore=true;
    let armed=true,nested;
    intercept(s,"pendingEntry",v=>{if(armed && v===null){
        armed=false;s.stop();backend.snapshot=live;nested=s.restore();
    }});
    s.observe();
    assert.equal(nested,false);
    assert.equal(s.busy,false);
    assert.equal(requests.length,1);
    assert.equal(s.scheduled.length,0);
    assert.equal(s.restore(),true);
    assert.equal(requests.length,2);
});
test("cancellation during acknowledgement must not rearm the observation deadline",()=>{
    const {s,acknowledge}=fixture();s.advance();const owner=s.pendingOwner;
    intercept(s,"acknowledged",v=>{if(v)s.stop();});
    acknowledge(owner);
    assert.equal(s.busy,false);
    assert.equal(s.observationDeadline.running,false);
    assert.ok(s.message.includes("중단"));
});
test("arrival during acknowledgement must not rearm the retired observation deadline",()=>{
    const {s,backend,snapshot,acknowledge}=fixture();s.advance();const owner=s.pendingOwner;
    intercept(s,"acknowledged",v=>{if(v){backend.snapshot=snapshot("niri:1");s.checkSnapshot();}});
    acknowledge(owner);
    assert.equal(s.pendingOwner,null);
    assert.equal(s.confirmed,1);
    assert.equal(s.scheduled.length,1);
    assert.equal(s.observationDeadline.running,false);
});
test("an acknowledgement without an assigned move owner is ignored",()=>{
    const {s,acknowledge}=fixture();
    s.pendingEntry=s.remaining[0];
    acknowledge(null);
    assert.equal(s.acknowledged,false);
    assert.equal(s.observationDeadline.running,false);
});
test("a no-op arrival cancelled by a progress observer cannot schedule another move",()=>{
    const {s,backend,snapshot,requests}=fixture();
    backend.snapshot=snapshot("niri:1");
    intercept(s,"confirmed",()=>s.stop());
    s.advance();
    assert.equal(s.busy,false);
    assert.equal(requests.length,0);
    assert.equal(s.scheduled.length,0);
    assert.ok(s.message.includes("중단"));
});
