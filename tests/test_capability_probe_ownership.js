// SPDX-License-Identifier: MIT
const fs=require("node:fs"),path=require("node:path"),test=require("node:test"),assert=require("node:assert/strict");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/CapabilityMonitor.qml"),"utf8");
function fixture(){
    const s={state:{complete:false,tag:"initial"},probePending:false,probeGate:{phase:"idle"},
        attempts:0,refreshQueued:false,standaloneMode:true,backoff:[2000,4000,8000,15000,30000,60000],
        retry:{interval:0,armed:false,stop(){this.armed=false;},restart(){this.armed=true;}},
        request:{running:false,busy:false,calls:0,start(){this.calls++;if(this.busy||this.running)return false;this.running=true;return true;}},
        Quickshell:{shellPath:x=>x},ActionQueue:{capabilities:(_prev,result)=>({complete:result.ok===true,tag:result.tag||"failed"})}};
    Object.defineProperty(s,"running",{get:()=>s.request.running||(source.includes("probePending ||")&&s.probePending)});
    const names=["probe","refresh","accept"];
    const fns=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6);}).join("\n");
    Object.assign(s,new Function("s","with(s){"+fns+";return {"+names.join(",")+"}}")(s));
    return s;
}
function during(obj,key,fn){
    let v=obj[key],once=false;
    Object.defineProperty(obj,key,{get:()=>v,set:next=>{v=next;if(!once){once=true;fn();}}});
}
function reply(s,ok,tag){s.request.running=false;s.accept({ok,tag});}
test("refresh between bridge running false and finished cannot consume a synthetic failure",()=>{
    const s=fixture();assert.ok(s.probe(false));
    s.request.busy=true;s.request.running=false;s.refresh();
    assert.equal(s.request.calls,1);assert.equal(s.state.tag,"initial");assert.equal(s.refreshQueued,true);
    s.request.busy=false;s.accept({ok:true,tag:"first"});
    assert.equal(s.state.tag,"first");assert.equal(s.request.calls,2);assert.equal(s.refreshQueued,false);
    reply(s,true,"second");assert.equal(s.state.tag,"second");assert.equal(s.running,false);
});
test("state notification refresh is not overwritten by old completion retry",()=>{
    const s=fixture();s.probe(false);during(s,"state",()=>{s.refresh();s.refresh();});
    reply(s,false,"first");assert.equal(s.request.calls,2);assert.equal(s.retry.armed,false);
    assert.equal(s.attempts,1);assert.equal(s.refreshQueued,false);reply(s,true,"second");
    assert.equal(s.state.tag,"second");assert.equal(s.running,false);
});
test("refresh during reservation coalesces without a nested launch",()=>{
    const s=fixture();during(s,"attempts",()=>s.refresh());assert.ok(s.probe(false));
    assert.equal(s.request.calls,1);assert.equal(s.refreshQueued,true);reply(s,true,"first");
    assert.equal(s.request.calls,2);reply(s,true,"second");assert.equal(s.running,false);
});
test("terminal retirement retains refresh raised when logical pending becomes false",()=>{
    const s=fixture();s.probe(false);during(s,"probePending",()=>s.refresh());
    reply(s,true,"first");assert.equal(s.request.calls,2);assert.equal(s.refreshQueued,false);
    reply(s,true,"second");assert.equal(s.running,false);
});
test("ordinary failure schedules bounded retry and complete snapshot suppresses it",()=>{
    const s=fixture();s.probe(false);reply(s,false,"first");assert.equal(s.retry.interval,2000);
    assert.equal(s.retry.armed,true);s.probe(false);reply(s,true,"second");
    assert.equal(s.retry.armed,false);assert.equal(s.probe(false),false);
});
