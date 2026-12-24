// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const History=require("./qml_js_loader.js")("CaptureHistory.js");
const Options=require("./qml_js_loader.js")("RecordingOptions.js");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/RecordingState.qml"),"utf8");
function fixture(){
    const file="/tmp/Recordings/marshmallow-20261207-123456-"+"a".repeat(32)+".webm";
    const target={path:file,savedAt:1},calls=[];
    const s={allowed:true,busy:false,resultBusy:false,resultGate:{attempt:null},launchGate:{attempt:null},finishGate:{attempt:null},
        resultTarget:null,resultKind:"",resultTicket:0,resultEpoch:0,resultInfo:{old:true},message:"",recentRecordings:[target],
        History,Quickshell:{shellPath:x=>x},Options,audioChoice:"none",targetKind:"monitor",multipleSources:false,activeOptions:null,activeStreams:[],lastResult:null,resultSerial:0,resultWorker:{running:false,start(args){calls.push(args);this.running=true;return true}}};
    const names=[...source.matchAll(/^    function (\w+)\(/gm)].map(m=>m[1]);
    const funcs=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+funcs+";return {"+names.join(",")+"};}")(s));
    const allowedHandler=source.slice(source.indexOf("    onAllowedChanged:"),source.indexOf("\n    onNativeModeChanged:"));
    const historyHandler=source.slice(source.indexOf("    onRecentRecordingsChanged:"),source.indexOf("\n    property int elapsed:"));
    const make=(src)=>new Function("s","with(s){"+src.slice(src.indexOf(":")+1)+"}");
    function revoke(){s.allowed=false;make(allowedHandler)(s);s.allowed=true;}
    function replace(rows){s.recentRecordings=rows;make(historyHandler)(s);}
    const done=()=>{s.resultWorker.running=false;s.finishResult({ok:true,value:{path:file,bytes:1024,duration:1}})};
    return {s,file,target,calls,revoke,replace,done};
}
function intercept(s,key,fn){let v=s[key];Object.defineProperty(s,key,{get:()=>v,set:n=>{v=n;fn(n)}})}
test("lock or row retirement during any result publication prevents helper launch",()=>{
    for(const key of ["resultTarget","resultKind","resultTicket","resultInfo"]){
        for(const reason of ["lock","row"]){
            const {s,file,target,calls,revoke,replace}=fixture();let armed=true;
            intercept(s,key,()=>{if(armed){armed=false;
                if(reason==="lock")revoke();else{replace([]);replace([target]);}
                assert.equal(s.start(),false);
                assert.equal(s.runResult("play",file),false);
            }});
            assert.equal(s.runResult("inspect",file),false,key);
            assert.equal(calls.length,0);assert.equal(s.resultTarget,null);
            assert.equal(s.resultGate.attempt,null);assert.equal(s.runResult("inspect",file),true);
        }
    }
});
test("retired result cannot publish after the same row returns",()=>{
    const {s,file,target,replace,done}=fixture();assert.equal(s.runResult("inspect",file),true);
    replace([]);replace([target]);done();assert.equal(s.resultInfo,null);
    assert.equal(s.resultGate.attempt,null);assert.equal(s.runResult("inspect",file),true);
    done();assert.equal(s.resultInfo.target,target);
});
test("completion owns publication and cleanup; nested playback is rejected",()=>{
    const {s,file,target,calls,done}=fixture();assert.equal(s.runResult("inspect",file),true);
    let nested=null;
    intercept(s,"resultTarget",v=>{if(!v)nested=s.runResult("play",file)});
    done();assert.equal(nested,false);assert.equal(s.resultInfo.target,target);
    assert.equal(calls.length,1);assert.equal(s.resultGate.attempt,null);
    assert.equal(s.runResult("play",file),true);assert.equal(calls.length,2);
});

test("retired metadata is cleared on history removal during and after publication",()=>{
    const {s,file,target,replace,done}=fixture();assert.equal(s.runResult("inspect",file),true);
    let armed=true;
    intercept(s,"resultInfo",v=>{if(v&&armed){armed=false;replace([]);replace([target]);}});
    done();assert.equal(s.resultInfo,null);
    assert.equal(s.runResult("inspect",file),true);done();assert.equal(s.resultInfo.target,target);
    replace([]);replace([target]);assert.equal(s.resultInfo,null);
});
