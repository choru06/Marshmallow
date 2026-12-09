// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/DeviceState.qml"),"utf8");
function fixture(full){
    const modern=source.includes("    function queueRead(");
    const s={revision:3,serial:0,activeRead:0,mutationBusy:false,mutationToken:0,
        mutationOwner:null,mutationRevision:0,queuedRead:full?2:1,pending:true,pendingFull:full,
        readGate:{launching:false,finishing:false},mutationGate:{busy:false,registering:null,finishing:0,draining:false,deferred:[],retiring:new Set()},
        scopedMutations:{},scopedFields:{audio:["sound"],network:["wifi"]},viewers:[],watch(){},plainSnapshot:v=>v,liveRadios:["wifi"],helper:"/bridge.py",standaloneMode:false,
        value:{wifi:{}},stale:false,message:"",reader:{running:false,full:false,generation:0,ticket:0,calls:[],
            start(args){this.calls.push(args);return true;}},Qt:{callLater(){}},
        object:v=>v!==null&&typeof v==="object",validSnapshot:()=>true,validPartial:()=>false,
        accept(){},finishScopedMutation(){}};
    if(modern) {
        Object.defineProperty(s,"pending",{get:()=>s.queuedRead!==0});
        Object.defineProperty(s,"pendingFull",{get:()=>s.queuedRead===2});
    }
    const names=["queueRead","failed","refresh","pump","finishRead","forget","liveMutation","canBeginScopedMutation","beginScopedMutation","registerMutation","drainMutationCompletions","beginMutation","finishMutation","completeMutation","finishScopedMutation","publishScopedMutation","publishMutation"].filter(n=>source.includes("    function "+n+"("));
    const fns=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6);}).join("\n");
    Object.assign(s,new Function("s","with(s){"+fns+";return {"+names.join(",")+"}}")(s));
    return s;
}
function during(s,field,callback){
    let v=s[field],once=false;
    Object.defineProperty(s,field,{get:()=>v,set:next=>{v=next;if(!once){once=true;callback(next);}}});
}
test("mutation during read registration cannot lose the invalidated full read or start it",()=>{
    for(const full of [false,true]){
        const s=fixture(full);
        during(s,"activeRead",()=>{s.beginMutation("owner");s.mutationBusy=true;});
        s.pump();
        assert.equal(s.reader.calls.length,0);
        assert.equal(s.activeRead,0);
        assert.equal(s.pending,true);
        assert.equal(s.pendingFull,full);
    }
});
test("rejected reader start releases its slot and queues a full recovery",()=>{
    const s=fixture(false);let fail=true;
    s.reader.start=function(args){this.calls.push(args);return !fail;};
    s.pump();
    assert.equal(s.activeRead,0);
    assert.equal(s.pending,true);assert.equal(s.pendingFull,true);assert.equal(s.stale,true);
    fail=false;s.pump();
    assert.equal(s.reader.calls.length,2);
    assert.equal(s.reader.calls[1][2],"status-live");
    assert.equal(s.pending,false);assert.equal(s.activeRead,2);
});
test("a full refresh during glance dequeue is preserved without reentrant launch",()=>{
    const s=fixture(false);
    during(s,source.includes("    function queueRead(")?"queuedRead":"pending",()=>s.refresh(true));
    s.pump();
    assert.equal(s.reader.calls.length,1);
    assert.equal(s.reader.calls[0][2],"glance-live");
    assert.equal(s.pending,true);assert.equal(s.pendingFull,true);
    s.activeRead=0;s.pump();
    assert.equal(s.reader.calls.length,2);assert.equal(s.reader.calls[1][2],"status-live");
});
test("provider loss during full mutation completion requires a fresh fallback",()=>{
    const s=fixture(false);s.beginMutation("owner");
    const token=s.mutationToken;
    s.revision++;
    if(s.queueRead)s.queueRead(true);else{s.pending=true;s.pendingFull=true;}
    s.finishMutation(token,{ok:true,value:{}});
    assert.equal(s.pending,true);assert.equal(s.pendingFull,true);assert.equal(s.mutationToken,0);
});
test("ordinary full mutation still satisfies queued refresh",()=>{
    const s=fixture(true);s.beginMutation("owner");
    s.finishMutation(s.mutationToken,{ok:true,value:{}});
    assert.equal(s.pending,false);assert.equal(s.pendingFull,false);
});

test("exclusive registration rejects nested scoped or exclusive writers",()=>{
    const s=fixture(false);let nested;
    during(s,"revision",()=>{nested=s.beginScopedMutation("nested","audio");});
    const token=s.beginMutation("owner");
    assert.equal(nested,0);assert.equal(token,1);assert.equal(s.mutationOwner,"owner");
    assert.equal(Object.keys(s.scopedMutations).length,0);
});
test("scoped registration rejects same-scope and exclusive nesting but allows independent leases later",()=>{
    const s=fixture(false);let nested;
    during(s,"revision",()=>{nested=s.beginMutation("nested");});
    const token=s.beginScopedMutation("owner","audio");
    assert.equal(nested,0);assert.equal(token,1);
    assert.equal(s.scopedMutations.audio.owner,"owner");
    assert.equal(s.beginScopedMutation("other","network"),2);
    assert.equal(s.beginScopedMutation("other","audio"),0);
});
test("owner loss before or during lease publication never returns a usable token",()=>{
    for(const field of ["revision","mutationOwner","mutationToken"]){
        const s=fixture(false);
        during(s,field,()=>s.forget("owner"));
        assert.equal(s.beginMutation("owner"),0);assert.equal(s.mutationToken,0);
        assert.equal(s.mutationOwner,null);assert.equal(s.beginMutation("other")>0,true);
    }
    const s=fixture(false);
    during(s,"scopedMutations",()=>s.forget("owner"));
    assert.equal(s.beginScopedMutation("owner","audio"),0);
    assert.equal(Object.keys(s.scopedMutations).length,0);
    assert.equal(s.beginScopedMutation("other","audio")>0,true);
});
test("retiring token cannot reenter completion or acquire another lease from release notification",()=>{
    const s=fixture(false),token=s.beginMutation("owner");let nested,calls=0;
    s.accept=()=>{calls++;if(calls===1)s.finishMutation(token,{ok:true,value:{}});};
    during(s,"mutationToken",()=>{nested=s.beginMutation("nested");});
    s.finishMutation(token,{ok:true,value:{}});
    assert.equal(calls,1);assert.equal(nested,0);assert.equal(s.mutationToken,0);
    assert.equal(s.beginMutation("other")>0,true);
});

test("read completion is not reentrant and a write during publication keeps the stale mark",()=>{
    const s=fixture(true);
    s.activeRead=7;s.reader.ticket=7;s.reader.generation=s.revision;s.reader.full=true;s.stale=true;
    let calls=0;
    s.validSnapshot=()=>true;
    s.accept=()=>{calls++;s.finishRead(7,{ok:true,value:{wifi:{},dnd:{}}});s.revision++;};
    s.finishRead(7,{ok:true,value:{wifi:{},dnd:{}}});
    assert.equal(calls,1);assert.equal(s.activeRead,0);
    assert.equal(s.stale,true);
    assert.equal(s.readGate.finishing,false);
});
