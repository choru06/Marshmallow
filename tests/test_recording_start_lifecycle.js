// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/RecordingState.qml"),"utf8");
function fixture(){
    const timer=()=>({running:false,restart(){this.running=true},start(){this.running=true},stop(){this.running=false}});
    const s={resultBusy:false,resultInfo:null,resultGate:{attempt:null},nativeMode:false,allowed:true,phase:"idle",generation:0,launchGate:{attempt:null},aborting:false,exitSeen:false,
        exitStatus:-1,exitCode:-1,terminal:null,stopReason:"",shutdownArmed:false,elapsed:0,startedAt:0,
        message:"",lastPath:"",startup:timer(),preparation:timer(),shutdown:timer(),drain:timer(),
        worker:{running:false,signals:[],signal(n){this.signals.push(n)}},Quickshell:{shellPath:s=>s}};
    Object.defineProperty(s,"busy",{get:()=>s.phase!=="idle"||s.worker.running});
    const names=[...source.matchAll(/^    function (\w+)\(/gm)].map(x=>x[1]);
    const functions=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"};}")(s));
    function revoke(){
        s.allowed=false;
        if(s.launchGate.attempt)s.launchGate.attempt.retired=true;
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
