// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const History=require("./qml_js_loader.js")("CaptureHistory.js");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/RecordingState.qml"),"utf8");
function fixture(){
    const timer=()=>({running:false,restart(){this.running=true},start(){this.running=true},stop(){this.running=false}});
    const s={resultBusy:false,resultInfo:null,resultGate:{attempt:null},nativeMode:false,allowed:true,phase:"idle",generation:0,launchGate:{attempt:null},aborting:false,exitSeen:false,
        exitStatus:-1,exitCode:-1,terminal:null,stopReason:"",shutdownArmed:false,elapsed:0,startedAt:0,
        message:"",lastPath:"",recentRecordings:[],History,finishGate:{attempt:null},startup:timer(),preparation:timer(),shutdown:timer(),drain:timer(),
        worker:{running:false,signals:[],signal(n){this.signals.push(n)}},Quickshell:{shellPath:s=>s}};
    Object.defineProperty(s,"busy",{get:()=>s.phase!=="idle"||s.worker.running});
    Object.defineProperty(s,"stoppable",{get:()=>s.busy&&s.phase!=="stopping"&&!s.exitSeen&&s.worker.running});
    const names=[...source.matchAll(/^    function (\w+)\(/gm)].map(x=>x[1]);
    const functions=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"};}")(s));
    function revoke(){
        s.allowed=false;
        if(s.launchGate.attempt)s.launchGate.attempt.retired=true;
        if(s.retireFinish)s.retireFinish("revoked");
        if(s.busy)s.abort("revoked");
        s.allowed=true;
    }
    return {s,revoke};
}
test("transient session revocation before process start never launches",()=>{
    for(const boundary of ["generation","phase","command"]){
        const {s,revoke}=fixture();
        const obj=boundary==="command"?s.worker:s;
        let value=obj[boundary];
        Object.defineProperty(obj,boundary,{get:()=>value,set:v=>{
            value=v;
            if(boundary!=="phase"||v==="selecting")revoke();
        }});
        assert.equal(s.start(),false,boundary);
        assert.equal(s.phase,"idle");assert.equal(s.worker.running,false);
        assert.equal(s.startup.running,false);assert.equal(s.preparation.running,false);
    }
});
test("reentrant launch during initial publication cannot replace the request",()=>{
    const {s}=fixture();let generation=0,reentered;
    Object.defineProperty(s,"generation",{get:()=>generation,set:v=>{
        generation=v;
        if(v===1)reentered=s.start();
    }});
    assert.equal(s.start(),true);
    assert.equal(reentered,false);
    assert.equal(s.generation,1);
    assert.equal(s.worker.running,true);
});
test("ordinary start and revocation after dispatch remain supported",()=>{
    const {s,revoke}=fixture();assert.equal(s.start(),true);
    assert.equal(s.phase,"selecting");assert.equal(s.worker.running,true);
    revoke();assert.equal(s.phase,"stopping");assert.deepEqual(s.worker.signals,[15]);
    s.worker.running=false;s.finish(s.generation);assert.equal(s.phase,"idle");
    assert.equal(s.start(),true);
});

test("late process start after the startup watchdog has retired it remains bounded",()=>{
    const {s}=fixture();assert.equal(s.start(),true);
    s.worker.running=false;s.finish(s.generation);
    assert.equal(s.phase,"idle");
    s.worker.running=true;
    if(s.handleStarted)s.handleStarted();
    else {s.armShutdown();s.worker.signal(15);}
    assert.equal(s.phase,"stopping");
    assert.equal(s.aborting,true);assert.equal(s.shutdown.running,true);
    assert.deepEqual(s.worker.signals,[15]);
    assert.equal(s.start(),false);
    s.worker.running=false;s.finish(s.generation);
    assert.equal(s.phase,"idle");
    assert.equal(s.start(),true);
});

test("native backend changes during start cannot dispatch either retired backend",()=>{
    for (const boundary of ["generation","phase","command"]) {
        const {s}=fixture();
        const obj=boundary==="command"?s.worker:s;
        let value=obj[boundary];
        Object.defineProperty(obj,boundary,{get:()=>value,set:v=>{
            value=v;
            if(boundary!=="phase"||v==="selecting") {
                if(s.launchGate.attempt)s.launchGate.attempt.retired=true;
                s.nativeMode=!s.nativeMode;
                if(s.busy)s.abort("backend changed");
            }
        }});
        assert.equal(s.start(),false,boundary);
        assert.equal(s.worker.running,false);
        assert.equal(s.phase,"idle");
    }
});

test("recording path classifier isolates backend and rejects traversal or malformed files",()=>{
    const {s}=fixture();
    const portal="/tmp/Recordings/marshmallow-20261207-123456-"+"a".repeat(32)+".webm";
    const local="/tmp/Recordings/marshmallow-native-1760000000-123456789-12-0.webm";
    for(const [file,expected] of [[portal,[true,true,false]],[local,[true,false,true]]])
        for(const [i,mode] of [undefined,false,true].entries()) assert.equal(s.validPath(file,mode),expected[i]);
    for(const file of [null,0,"","relative/Recordings/x.webm",portal+"/x",portal+"\0",
        portal.replace("/tmp/","/tmp/../"),local.replace("123456789","12345678"),
        portal.replace("Recordings","Downloads"),portal.replace(".webm",".mp4"),"/".repeat(4097)])
        for(const mode of [undefined,false,true]) assert.equal(s.validPath(file,mode),false);
});

function completeSaved(s,file) {
    assert.equal(s.start(),true);
    s.accept(JSON.stringify({phase:"connecting"}));
    s.accept(JSON.stringify({phase:"stopping"}));
    s.accept(JSON.stringify({phase:"saved",path:file}));
    s.worker.running=false;
    s.exitSeen=true;s.exitCode=0;s.exitStatus=0;
    s.finish(s.generation);
}
const savedFile=n=>"/tmp/Recordings/marshmallow-20261207-123456-"+String(n).padStart(32,"0")+".webm";
test("completion revocation at each publication boundary preserves prior history",()=>{
    for(const key of ["lastPath","recentRecordings","message","phase"]){
        const {s,revoke}=fixture();
        completeSaved(s,savedFile(1));
        const prior=s.recentRecordings;
        let value=s[key],armed=true;
        Object.defineProperty(s,key,{get:()=>value,set:v=>{
            value=v;
            const hit=key==="lastPath"?v===savedFile(2):key==="recentRecordings"?v[0]?.path===savedFile(2):
                key==="message"?v.includes("저장했습니다"):v==="idle";
            if(armed&&hit){armed=false;revoke();}
        }});
        completeSaved(s,savedFile(2));
        assert.equal(armed,false,key);
        assert.equal(s.phase,"idle",key);
        assert.equal(s.lastPath,savedFile(1),key);
        assert.equal(s.recentRecordings,prior,key);
        assert.equal(s.message,"revoked",key);
        completeSaved(s,savedFile(3));
        assert.equal(s.lastPath,savedFile(3),key);
        assert.equal(s.recentRecordings.length,2,key);
    }
});
test("completion cannot reenter finish or start from an idle publication",()=>{
    const {s}=fixture();
    let value=s.phase,nested=null;
    Object.defineProperty(s,"phase",{get:()=>value,set:v=>{
        value=v;
        if(v==="idle"){
            s.finish(s.generation);
            nested=[s.start(),s.canUseResult(savedFile(1))];
        }
    }});
    completeSaved(s,savedFile(1));
    assert.deepEqual(nested,[false,false]);
    assert.equal(s.phase,"idle");
    assert.equal(s.recentRecordings.length,1);
    assert.equal(s.generation,1);
    assert.equal(s.start(),true);
});

test("revocation does not resurrect a history row removed by an earlier observer",()=>{
    const {s,revoke}=fixture();
    completeSaved(s,savedFile(1));
    let value=s.lastPath;
    const independentlyChanged=[];
    Object.defineProperty(s,"lastPath",{get:()=>value,set:v=>{
        value=v;
        if(v===savedFile(2))s.recentRecordings=independentlyChanged;
    }});
    let msg=s.message;
    Object.defineProperty(s,"message",{get:()=>msg,set:v=>{
        msg=v;
        if(v.includes("저장했습니다"))revoke();
    }});
    completeSaved(s,savedFile(2));
    assert.equal(s.recentRecordings,independentlyChanged);
    assert.equal(s.lastPath,savedFile(1));
    assert.equal(s.message,"revoked");
});

test("progress publication cannot overwrite a synchronous revocation or rearm preparation",()=>{
    for(const target of ["connecting","recording","stopping"]){
        const {s,revoke}=fixture();
        assert.equal(s.start(),true);
        if(target!=="connecting")s.accept(JSON.stringify({phase:"connecting"}));
        if(target==="stopping")s.accept(JSON.stringify({phase:"recording"}));
        let phase=s.phase,armed=true;
        Object.defineProperty(s,"phase",{get:()=>phase,set:v=>{
            phase=v;
            if(armed&&v===target){armed=false;revoke();}
        }});
        s.accept(JSON.stringify({phase:target,reason:"time-limit"}));
        assert.equal(armed,false,target);
        assert.equal(s.phase,"stopping",target);
        assert.equal(s.message,"revoked",target);
        assert.equal(s.preparation.running,false,target);
        assert.deepEqual(s.worker.signals,[15]);
        s.worker.running=false;s.finish(s.generation);
        assert.equal(s.phase,"idle");
    }
});
test("manual stop revoked synchronously does not send SIGINT after SIGTERM",()=>{
    const {s,revoke}=fixture();
    assert.equal(s.start(),true);
    s.accept(JSON.stringify({phase:"connecting"}));
    let phase=s.phase,armed=true;
    Object.defineProperty(s,"phase",{get:()=>phase,set:v=>{
        phase=v;if(armed&&v==="stopping"){armed=false;revoke();}
    }});
    assert.equal(s.stop(),false);
    assert.deepEqual(s.worker.signals,[15]);
    assert.equal(s.message,"revoked");
    assert.equal(s.preparation.running,false);
});
test("shutdown deadline cannot be armed after exit during its ownership publication",()=>{
    const {s}=fixture();
    assert.equal(s.start(),true);
    s.accept(JSON.stringify({phase:"connecting"}));
    let armed=s.shutdownArmed;
    Object.defineProperty(s,"shutdownArmed",{get:()=>armed,set:v=>{
        armed=v;if(v){s.exitSeen=true;s.worker.running=false;}
    }});
    assert.equal(s.stop(),false);
    assert.equal(s.shutdown.running,false);
    assert.deepEqual(s.worker.signals,[]);
    s.finish(s.generation);
    assert.equal(s.phase,"idle");
});
