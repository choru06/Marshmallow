// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/CaptureState.qml"), "utf8");

// Execute production QML methods with only the process, timer and surface
// boundaries replaced. Qt binding and input tests live in test_capture_qml.py.
function fixture() {
    const timer = () => ({running:false, interval:0, start(){this.running=true;}, stop(){this.running=false;}, restart(){this.running=true;}});
    const worker = {running:false};
    let openerCreations = 0;
    const openerComponent = {createObject() { ++openerCreations; return {running:false, editSource:null, ticket:0}; }};
    const state = {available:true, standaloneMode:true, portalMode:false,
        mode:"full", delaySeconds:0, includePointer:false, outputName:"DP-1", captureOutput:"",
        phase:"idle", opening:false, serial:0, remainingSeconds:0, statusText:"", errorMessage:"",
        scheduledAt:0, cancelRequested:false, timedOut:false, activeRequest:null, failedRequest:null,
        recentCaptures:[], surfaces:[], worker, opener:null, openerComponent, helper:"capture.py", busyMessage:"busy",
        hideRequested(){}, completed(){}, countdown:timer(), settle:timer(), preparationDeadline:timer(),
        launchCheck:timer(), deadline:timer(), openLaunchCheck:timer(), openDeadline:timer(),
        Format:{validCaptureDelay: n => Number.isInteger(n) && n >= 0 && n <= 60},
        History:{remember:(rows,value)=>[value,...rows],find:(rows,key)=>rows.find(row=>row.path===key)},
        Quickshell:{clipboardText:""}
    };
    state.capture = state;
    Object.defineProperties(state, {busy:{get:()=>state.phase!=="idle"},
        supportedModes:{get:()=>state.portalMode?["portal"]:state.standaloneMode?["full","current","region"]:["full","current","region","window"]},
        copyingImage:{get:()=>state.opening&&state.opener.copyImage},
        editingImage:{get:()=>state.opening&&state.opener.editSource!==null}});
    const starts = [...source.matchAll(/^    function (\w+)\(/gm)];
    const bodies = starts.map(m=>{const i=m.index,e=source.indexOf("\n",i);return source.slice(i,source.slice(i,e).trimEnd().endsWith("}")?e:source.indexOf("\n    }",i)+6);});
    Object.assign(state,new Function("state","with(state){\n"+bodies.join("\n")+"\nreturn {"+starts.map(m=>m[1]).join(",")+"};}")(state));
    function start(mode="current",delay=3,pointer=true,output="DP-1") {
        assert.ok(state.startForOutput(mode,delay,pointer,output));
    }
    function fail() { worker.running=false; state.presentResult({ok:false,message:"저장 실패"}); }
    return {state,worker,start,fail,get openerCreations(){return openerCreations;}};
}
test("a failed capture keeps its original settings in shared state after the panel disappears",()=>{
    const f=fixture();f.start();f.fail();
    assert.deepEqual(f.state.failedRequest,{mode:"current",delay:3,pointer:true,output:"DP-1",standalone:true,portal:false});
    assert.ok(f.state.canRetry("current",3,true,"DP-1"));
});
test("same-settings retry never silently switches to another display or edited options",()=>{
    const f=fixture();f.start();f.fail();
    for(const args of [["current",3,true,"DP-2"],["current",5,true,"DP-1"],["current",3,false,"DP-1"],["full",3,true,"DP-1"]]) {
        assert.equal(f.state.canRetry(...args),false);assert.equal(f.state.retryFailed(...args),false);
    }
    assert.equal(f.state.phase,"idle");
    assert.ok(f.state.retryFailed("current",3,true,"DP-1"));
    assert.equal(f.state.captureOutput,"DP-1");
    assert.equal(f.state.failedRequest,null);
});
test("capture dispatch uses the frozen request rather than changed panel settings",()=>{
    const f=fixture();f.start();f.state.mode="region";f.state.includePointer=false;f.state.outputName="DP-2";
    f.state.prepareCapture(true);f.state.beginCapture();
    assert.deepEqual(f.worker.command.slice(-4),["capture-wayland","current","true","DP-1"]);
});
test("cancel and a new accepted capture clear the previous retry offer",()=>{
    const f=fixture();f.start();f.fail();assert.ok(f.state.failedRequest);
    assert.ok(f.state.retryFailed("current",3,true,"DP-1"));
    assert.equal(f.state.failedRequest,null);
    assert.ok(f.state.cancel());assert.equal(f.state.failedRequest,null);
    f.start();f.fail();f.start("full",0,false,"DP-2");assert.equal(f.state.failedRequest,null);
});
test("unrelated result action cannot turn its failure into a capture retry",()=>{
    const f=fixture();f.start();f.fail();assert.ok(f.state.failedRequest);
    assert.ok(f.state.runResultAction(["open-path","file","/tmp/example.png"]));
    assert.equal(f.state.failedRequest,null);
});
test("backend change before dispatch fails without running another capture mode",()=>{
    const f=fixture();f.start();f.state.portalMode=true;f.state.prepareCapture(true);f.state.beginCapture();
    assert.equal(f.worker.running,false);assert.equal(f.state.phase,"idle");
    assert.equal(f.state.canRetry("current",3,true,"DP-1"),false);
});

test("result actions lazily create and reuse their worker without creating one for capture",()=>{
    const f=fixture();
    assert.equal(f.state.opener,null);
    f.start();f.fail();
    assert.equal(f.state.opener,null);
    assert.equal(f.openerCreations,0);
    assert.ok(f.state.runResultAction(["open-path","file","/tmp/example.png"]));
    const first=f.state.opener;
    assert.equal(f.openerCreations,1);
    assert.equal(f.state.runResultAction(["copy-image","/tmp/example.png"]),false);
    first.running=false;f.state.opening=false;
    assert.ok(f.state.runResultAction(["copy-image","/tmp/example.png"]));
    assert.equal(f.state.opener,first);
    assert.equal(f.openerCreations,1);
});
test("failed result worker construction never acquires the action lease",()=>{
    const f=fixture();
    f.state.openerComponent.createObject=()=>null;
    assert.equal(f.state.runResultAction(["open-path","file","/tmp/example.png"]),false);
    assert.equal(f.state.opening,false);
    assert.equal(f.state.opener,null);
    assert.ok(f.state.errorMessage);
});
