// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/ImeState.qml"),"utf8");
const Lookup=require("./qml_js_loader.js")("ImeLookupLogic.js");
function fixture(source) {
    const timer=()=>({running:false,restart(){this.running=true},stop(){this.running=false}});
    const s={requested:false,ready:false,lookupSession:{},consumedRevision:-1,state:null,showStatus:false,lastLabelRevision:0,
        message:"",lifecycleGate:{transition:null},Lookup,launchDeadline:timer(),statusDeadline:timer(),stopDeadline:timer(),
        worker:{running:false,signals:[],writes:[],signal(n){this.signals.push(n)},write(v){this.writes.push(v)}}};
    const starts=[...source.matchAll(/^    function (\w+)\(/gm)];
    const funcs=starts.map(m=>source.slice(m.index,source.indexOf("\n    }",m.index)+6)).join("\n");
    Object.assign(s,new Function("s","with(s){"+funcs+";return {"+starts.map(m=>m[1]).join(",")+"};}")(s));
    Object.defineProperty(s,"lookupActionable",{get:()=>s.requested&&s.ready&&s.worker.running&&s.state?.lookup&&s.state.rows.length&&s.consumedRevision!==s.state.revision});
    return s;
}
function intercept(s,key,callback) {
    let value=s[key];Object.defineProperty(s,key,{get:()=>value,set:v=>{value=v;callback(v)}});
}
function table() { return {revision:1,labelRevision:1,label:"한",aux:"",preedit:"",auxVisible:false,preeditVisible:false,
    lookup:true,rows:[{index:0,label:"1",text:"한"}],previous:false,following:false,cursor:0,rect:[0,0,0,0]}; }
test("disable at any launch publication boundary retires start",()=>{
    for(const key of ["requested","message","timer","running"]){
        const s=fixture(source);let armed=true;
        const revoke=()=>{if(armed){armed=false;s.setEnabled(false);assert.equal(s.setEnabled(true),false)}};
        if(key==="timer") s.launchDeadline.restart=function(){this.running=true;revoke()};
        else if(key==="running") intercept(s.worker,"running",v=>{if(v)revoke()});
        else intercept(s,key,v=>{if(v)revoke()});
        assert.equal(s.setEnabled(true),false,key);
        assert.equal(s.requested,false);assert.equal(s.ready,false);assert.equal(s.launchDeadline.running,false);
        assert.equal(s.worker.running,key==="running");
        assert.deepEqual(s.worker.signals,key==="running"?[15]:[]);
    }
});
test("retirement during ready or state publication cannot resurrect label status",()=>{
    for(const key of ["ready","state","lastLabelRevision","showStatus"]){
        const s=fixture(source);s.setEnabled(true);
        if(key!=="ready")s.accept({ready:true});
        intercept(s,key,v=>{if(v)s.setEnabled(false)});
        if(key==="ready")s.accept({ready:true});else s.accept({state:table()});
        assert.equal(s.requested,false);assert.equal(s.ready,false);assert.equal(s.state,null);
        assert.equal(s.showStatus,false);assert.equal(s.lastLabelRevision,0);assert.equal(s.statusDeadline.running,false);
    }
});
test("exit cleanup does not admit reentrant restart; later explicit enable succeeds",()=>{
    const s=fixture(source);s.setEnabled(true);s.accept({ready:true});s.worker.running=false;
    let nested;intercept(s,"requested",v=>{if(!v)nested=s.setEnabled(true)});
    s.workerExited();assert.equal(nested,false);assert.equal(s.ready,false);assert.equal(s.requested,false);
    assert.equal(s.worker.running,false);assert.equal(s.setEnabled(true),true);
});
test("normal session and explicit cancellation retain existing revision contract",()=>{
    const s=fixture(source);assert.equal(s.setEnabled(true),true);s.accept({ready:true});s.accept({state:table()});
    assert.equal(s.send("select",0,1,s.lookupSession),true);assert.equal(s.send("select",0,1,s.lookupSession),false);
    s.setEnabled(false);assert.deepEqual(s.worker.signals,[15]);assert.equal(s.stopDeadline.running,true);
    assert.equal(s.setEnabled(true),false);s.worker.running=false;s.workerExited();assert.equal(s.stopDeadline.running,false);
    assert.equal(s.setEnabled(true),true);
});

test("repeated cancellation never extends the first stop deadline",()=>{
    const s=fixture(source);s.setEnabled(true);
    let starts=0;s.stopDeadline.restart=function(){starts++;this.running=true};
    s.setEnabled(false);s.setEnabled(false);s.stopWorker();
    assert.equal(starts,1);
    assert.equal(s.stopDeadline.running,true);
});
