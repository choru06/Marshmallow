// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/SessionExtras.qml"), "utf8");

function fixture() {
    const callbacks = [], starts = [], signals = [];
    const watcher = {command: [], signal(n) { signals.push(n); }};
    let running = false;
    Object.defineProperty(watcher, "running", {configurable:true, get:()=>running,
        set(v) { running = v; if (v) starts.push(watcher.command.slice()); }});
    const s = {
        recording:false, recordingAllowed:true, recordingReady:false, recordingStopping:false,
        recordingMinutes:15, recordingDeadline:0, clipboardMessage:"", now:1,
        recordingGate:{launch:null, worker:null, closing:false},
        automaticPaste:false, clipboardHistory:{pinned:[],recent:[]},
        clipboardWatcher:watcher, clipboardStart:{running:false,
            restart(){this.running=true;}, stop(){this.running=false;}},
        helper:"session_extras.py", daemon:"", Qt:{callLater(fn){callbacks.push(fn);}},
        Date:{now:()=>100000},
        Logic:{addText(recent, text){return [text,...recent];}}
    };
    s.extras = s;
    const names = ["parse","setRecording","stopForSessionBoundary","recordingIntentCurrent",
        "stopRecording","finishRecordingWatcher","startedRecordingWatcher","checkRecordingLaunch",
        "acceptRecordingLine","recordingUsable","clearHistory"].filter(n=>source.includes("    function "+n+"("));
    const methods = names.map(name=>{
        const i=source.indexOf("    function "+name+"("), lineEnd=source.indexOf("\n",i);
        return name==="clearHistory" ? source.slice(i,lineEnd) : source.slice(i,source.indexOf("\n    }",i)+6);
    });
    Object.assign(s,new Function("s","with(s){"+methods.join("\n")+";return {"+names.join(",")+"};}")(s));
    const revoke = () => { s.recordingAllowed=false; s.stopForSessionBoundary(); s.recordingAllowed=true; };
    function send(value) {
        if(s.acceptRecordingLine) s.acceptRecordingLine(JSON.stringify(value));
        else {
            const block=source.slice(source.indexOf("    Process {\n        id: clipboardWatcher"),source.indexOf("    Timer {\n        id: clipboardStart"));
            const body=block.match(/onRead: line => \{([\s\S]*?)\n            \}/)[1];
            new Function("s","line","with(s){"+body+"}")(s,JSON.stringify(value));
        }
    }
    function exit() {
        if(s.finishRecordingWatcher) s.finishRecordingWatcher();
        else {
            const block=source.slice(source.indexOf("    Process {\n        id: clipboardWatcher"),source.indexOf("    Timer {\n        id: clipboardStart"));
            const body=block.match(/onExited: \{([\s\S]*?)\n        \}/)[1];
            new Function("s","with(s){"+body+"}")(s);
        }
    }
    return {s,starts,signals,watcher,revoke,send,exit,flush(){while(callbacks.length)callbacks.shift()();}};
}
function onceOnSet(object,key,fn) {
    const descriptor=Object.getOwnPropertyDescriptor(object,key);
    let value=object[key], fired=false;
    Object.defineProperty(object,key,{configurable:true,get:()=>descriptor?.get?descriptor.get():value,
        set(v){if(descriptor?.set)descriptor.set(v);else value=v;if(!fired){fired=true;fn(v);}}});
}

test("a lock/unlock during any launch publication cannot start a clipboard watcher",()=>{
    for(const boundary of ["recording","clipboardMessage","now","recordingDeadline","command","startup-timer"]){
        const f=fixture(),s=f.s;
        if(boundary==="startup-timer"){
            const restart=s.clipboardStart.restart.bind(s.clipboardStart);
            let first=true;s.clipboardStart.restart=()=>{restart();if(first){first=false;f.revoke();}};
        }else onceOnSet(boundary==="command"?f.watcher:s,boundary,()=>f.revoke());
        assert.equal(s.setRecording(true),false,boundary);
        assert.equal(f.starts.length,0,boundary);
        assert.equal(s.recording,false,boundary);
        assert.equal(s.recordingReady,false,boundary);
        assert.equal(s.recordingDeadline,0,boundary);
        assert.equal(s.clipboardStart.running,false,boundary);
        assert.deepEqual(s.clipboardHistory,{pinned:[],recent:[]});
        assert.equal(s.setRecording(true),true,"fresh "+boundary);
        assert.equal(f.starts.length,1,boundary);
    }
});
test("reentrant stop and start cannot replace the in-flight launch intent",()=>{
    const f=fixture(),s=f.s;let nested;
    onceOnSet(s,"clipboardMessage",()=>{s.setRecording(false);nested=s.setRecording(true);});
    assert.equal(s.setRecording(true),false);
    assert.equal(nested,false);
    assert.equal(f.starts.length,0);
    assert.equal(s.recording,false);
    assert.equal(s.setRecording(true),true);
    assert.equal(f.starts.length,1);
});
test("a failed executable start without exited releases the recording reservation",()=>{
    const f=fixture(),s=f.s;
    assert.equal(s.setRecording(true),true);
    f.watcher.running=false;
    if(s.checkRecordingLaunch)s.checkRecordingLaunch(s.recordingGate.worker);
    assert.equal(s.recording,false);
    assert.equal(s.recordingStopping,false);
    assert.equal(s.clipboardStart.running,false);
    assert.equal(s.setRecording(true),true);
    assert.equal(f.starts.length,2);
});
test("stop before started never signals a PID that is not yet available",()=>{
    const f=fixture(),s=f.s;
    assert.equal(s.setRecording(true),true);
    assert.equal(s.setRecording(false),true);
    assert.deepEqual(f.signals,[]);
    assert.equal(s.recordingStopping,true);
    assert.equal(s.setRecording(true),false);
    // The actual started signal may arrive while termination is pending.
    f.watcher.running=true;
    if(s.startedRecordingWatcher)s.startedRecordingWatcher();
    assert.deepEqual(f.signals,[15]);
    f.send({ready:true});f.send({text:"late secret"});
    assert.equal(s.recordingReady,false);
    assert.deepEqual(s.clipboardHistory,{pinned:[],recent:[]});
    f.watcher.running=false;
    f.exit();
    assert.equal(s.recordingStopping,false);
    assert.equal(s.setRecording(true),true);
});
test("ready publication cannot erase revocation or resurrect private history",()=>{
    const f=fixture(),s=f.s;
    assert.equal(s.setRecording(true),true);
    onceOnSet(s,"recordingReady",()=>f.revoke());
    f.send({ready:true});f.send({text:"late secret"});
    assert.equal(s.recording,false);
    assert.equal(s.recordingReady,false);
    assert.deepEqual(s.clipboardHistory,{pinned:[],recent:[]});
    assert.ok(s.clipboardMessage.includes("세션"));
    assert.equal(s.clipboardStart.running,false);
});
test("normal recording accepts one watcher, preserves late-exit fence and resumes explicitly",()=>{
    const f=fixture(),s=f.s;
    assert.equal(s.setRecording(true),true);
    assert.equal(s.setRecording(true),false);
    f.send({ready:true});f.send({text:"one"});
    assert.deepEqual(s.clipboardHistory.recent,["one"]);
    assert.equal(s.setRecording(false),true);
    assert.deepEqual(f.signals,[15]);
    f.watcher.running=false;
    assert.equal(s.setRecording(true),false);
    f.send({text:"late"});
    assert.deepEqual(s.clipboardHistory.recent,[]);
    f.exit();
    assert.equal(s.recordingStopping,false);
    assert.equal(s.setRecording(true),true);
    f.send({ready:true});f.send({text:"two"});
    assert.deepEqual(s.clipboardHistory.recent,["two"]);
    assert.equal(f.starts.length,2);
});

test("synchronous exit during launch cannot rearm the startup timer or admit a new owner",()=>{
    const f=fixture(),s=f.s;
    let nested;
    onceOnSet(f.watcher,"running",v=>{
        if(!v)return;
        f.watcher.running=false;
        onceOnSet(s,"recording",()=>{nested=s.setRecording(true);});
        f.exit();
    });
    assert.equal(s.setRecording(true),false);
    assert.equal(nested,false);
    assert.equal(s.recording,false);
    assert.equal(s.clipboardStart.running,false);
    assert.equal(f.starts.length,1);
    assert.equal(s.setRecording(true),true);
    assert.equal(f.starts.length,2);
});
test("a queued failure check cannot retire a newly approved recording",()=>{
    const f=fixture(),s=f.s;
    assert.equal(s.setRecording(true),true);
    const owner=s.recordingGate.worker;
    f.watcher.running=false;f.exit();
    assert.equal(s.setRecording(true),true);
    if(s.checkRecordingLaunch)s.checkRecordingLaunch(owner);
    f.send({ready:true});f.send({text:"fresh"});
    assert.equal(s.recording,true);
    assert.deepEqual(s.clipboardHistory.recent,["fresh"]);
});

test("the standalone daemon records without Python and Plasma keeps the helper",()=>{
    for(const [daemon,command] of [["/opt/mm/marshmallow-daemon",["/opt/mm/marshmallow-daemon","--clipboard-watch","15"]],
            ["",["python3","-B","session_extras.py","clipboard-watch","15"]]]){
        const f=fixture();f.s.daemon=daemon;
        assert.equal(f.s.setRecording(true),true);
        assert.deepEqual(f.starts,[command]);
    }
});
