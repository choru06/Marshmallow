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
    const process = () => ({running:false, processId:1234, ticket:0, kills:[], signal(number){this.kills.push(number);}});
    const worker = process(), opener = Object.assign(process(), {editSource:null});
    const state = {available:true, sessionAllowed:true, standaloneMode:true, portalMode:false,
        mode:"full", delaySeconds:0, includePointer:false, outputName:"DP-1", captureOutput:"",
        phase:"idle", opening:false, serial:0, remainingSeconds:0, statusText:"", errorMessage:"",
        scheduledAt:0, lastClockAt:0, cancelRequested:false, timedOut:false, activeRequest:null, failedRequest:null,
        recentCaptures:[], launchGate:{attempt:null}, completionGate:{busy:false}, resultGate:{launching:false,finishing:false}, surfaces:[], outputScreens:[{name:"DP-1"},{name:"DP-2"}], activeScreen:null, failedScreen:null,
        worker, opener, actionCommand:["python3", "capture.py"], busyMessage:"busy",
        hideRequested(){}, completed(){}, countdown:timer(), settle:timer(), preparationDeadline:timer(),
        launchCheck:timer(), deadline:timer(), cancellation:timer(), resultDrain:timer(), openLaunchCheck:timer(), openDeadline:timer(), openResultDrain:timer(),
        Format:{validCaptureDelay: n => Number.isInteger(n) && n >= 0 && n <= 60},
        History:{remember:(rows,value)=>[value,...rows],find:(rows,key)=>rows.find(row=>row.path===key)},
        Quickshell:{clipboardText:""}
    };
    Object.defineProperties(state, {busy:{get:()=>state.phase!=="idle"},
        supportedModes:{get:()=>state.portalMode?["portal"]:state.standaloneMode?["full","current","region"]:["full","current","region","window"]},
        copyingImage:{get:()=>state.opening&&opener.copyImage},
        editingImage:{get:()=>state.opening&&opener.editSource!==null}});
    const starts = [...source.matchAll(/^    function (\w+)\(/gm)];
    const bodies = starts.map(m=>{const i=m.index,e=source.indexOf("\n",i);return source.slice(i,source.slice(i,e).trimEnd().endsWith("}")?e:source.indexOf("\n    }",i)+6);});
    Object.assign(state,new Function("state","with(state){\n"+bodies.join("\n")+"\nreturn {"+starts.map(m=>m[1]).join(",")+"};}")(state));
    function start(mode="current",delay=3,pointer=true,output="DP-1") {
        assert.ok(state.startForOutput(mode,delay,pointer,output));
    }
    function fail() { worker.running=false; state.presentResult({ok:false,message:"저장 실패"}); }
    state.capture=state;
    state.trigger=(name,ticket=state[name].ticket)=>{
        const start=source.indexOf("        id: "+name+";");
        assert.ok(start>=0,name);
        const block=source.slice(start,source.indexOf("\n    }",start));
        const body=block.slice(block.indexOf("onTriggered:")+"onTriggered:".length);
        state[name].running=false;
        new Function("state","ticket","with(state){"+body+"}")(state,ticket);
    };
    state.notify=(name,event)=>{
        const start=source.indexOf("    Process {\n        id: "+name);
        const block=source.slice(start,source.indexOf("\n    }",start));
        const handler=block.match(new RegExp("^        on"+event+": (.+)$","m"));
        if(handler) new Function("state","with(state){"+handler[1]+"}")(state);
    };
    return {state,worker,opener,start,fail};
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

test("an overdue delayed capture never starts after the event loop resumes",()=>{
    const f=fixture();f.start("full",3,false);
    f.state.scheduledAt=Date.now()-120000;
    f.state.prepareCapture(true);
    f.state.beginCapture();
    assert.equal(f.worker.running,false);
    assert.equal(f.state.phase,"idle");
    assert.equal(f.state.canRetry("full",3,false,"DP-1"),true);
    assert.equal(f.state.countdown.running,false);
});
test("a capture that becomes stale during surface preparation is not dispatched",()=>{
    const f=fixture();f.start("full",0,false);
    assert.equal(f.state.phase,"settling");
    f.state.scheduledAt=Date.now()-120000;
    f.state.beginCapture();
    assert.equal(f.worker.running,false);
    assert.equal(f.state.phase,"idle");
    assert.equal(f.state.preparationDeadline.running,false);
});
test("waiting display also retires an expired request without a late timer callback",()=>{
    const f=fixture();f.start("full",5,false);
    f.state.tickWaiting(f.state.scheduledAt+2001);
    assert.equal(f.state.phase,"idle");
    assert.equal(f.state.countdown.running,false);
    assert.equal(f.worker.running,false);
});
test("clock rollback rejects a waiting request, small corrections do not grow the countdown",()=>{
    const f=fixture();f.start("full",5,false);
    const at=f.state.lastClockAt;
    f.state.tickWaiting(at+2000);
    assert.equal(f.state.remainingSeconds,3);
    f.state.tickWaiting(at+1500);
    assert.equal(f.state.remainingSeconds,3);
    f.state.tickWaiting(at-2000);
    assert.equal(f.state.phase,"idle");
    assert.equal(f.worker.running,false);
});
test("locking or deactivating a session retires waiting and settling requests",()=>{
    for(const delay of [0,3]){
        const f=fixture();f.start("full",delay,false);
        f.state.sessionAllowed=false;
        f.state.revokeCapture();
        assert.equal(f.state.phase,"idle");
        assert.equal(f.state.canRetry("full",delay,false,"DP-1"),false);
        assert.equal(f.state.startForOutput("full",0,false,"DP-1"),false);
        f.state.sessionAllowed=true;
        f.state.prepareCapture(true);f.state.beginCapture();
        assert.equal(f.worker.running,false);
        assert.equal(f.state.canRetry("full",delay,false,"DP-1"),true);
        assert.equal(f.state.retryFailed("full",delay,false,"DP-1"),true);
        if(delay)f.state.prepareCapture(true);
        f.state.beginCapture();
        assert.equal(f.worker.running,true);
    }
});
test("session policy is rechecked at both dispatch boundaries",()=>{
    for(const delay of [0,3]){
        const f=fixture();f.start("full",delay,false);
        f.state.sessionAllowed=false;
        if(delay)f.state.prepareCapture(true);
        f.state.beginCapture();
        assert.equal(f.worker.running,false);
        assert.equal(f.state.phase,"idle");
    }
});
test("revocation during an active capture requests normal helper cancellation",()=>{
    const f=fixture();f.start("full",0,false);f.state.beginCapture();
    assert.equal(f.worker.running,true);
    f.state.sessionAllowed=false;f.state.revokeCapture();
    assert.equal(f.state.phase,"cancelling");
    assert.deepEqual(f.worker.kills,[15]);
});

test("current-output capture refuses missing and duplicate names before hiding",()=>{
    for(const screens of [[],[{name:"DP-1"},{name:"DP-1"}]]) {
        const f=fixture();f.state.outputScreens=screens;
        assert.equal(f.state.startForOutput("current",0,false,"DP-1"),false);
        assert.equal(f.state.phase,"idle");
        assert.equal(f.worker.running,false);
    }
});
test("same-name replacement retires waiting and settling captures",()=>{
    for(const delay of [0,3]) {
        const f=fixture();f.start("current",delay,false);
        const screen=f.state.outputScreens[0];
        f.state.outputScreens=[{name:"DP-1"}];
        if(f.state.checkOutputIdentity)f.state.checkOutputIdentity();
        assert.equal(f.state.phase,"idle");
        assert.equal(f.worker.running,false);
        f.state.outputScreens=[screen];
        assert.equal(f.state.canRetry("current",delay,false,"DP-1"),false);
    }
});
test("failed current-output retry is retired but unrelated output changes are safe",()=>{
    const f=fixture();f.start();f.fail();
    const screen=f.state.outputScreens[0];
    f.state.outputScreens=[screen,{name:"DP-3"}];if(f.state.checkOutputIdentity)f.state.checkOutputIdentity();
    assert.equal(f.state.canRetry("current",3,true,"DP-1"),true);
    f.state.outputScreens=[];if(f.state.checkOutputIdentity)f.state.checkOutputIdentity();
    f.state.outputScreens=[screen];if(f.state.checkOutputIdentity)f.state.checkOutputIdentity();
    assert.equal(f.state.canRetry("current",3,true,"DP-1"),false);
});
test("dispatch independently rechecks the live output identity",()=>{
    const f=fixture();f.start("current",0,false);
    f.state.outputScreens=[{name:"DP-1"}];
    f.state.beginCapture();
    assert.equal(f.state.phase,"idle");
    assert.equal(f.worker.running,false);
});

test("output disappears after launch and returns before a failure: retry remains retired",()=>{
    const f=fixture();f.start("current",0,false);f.state.beginCapture();
    assert.equal(f.worker.running,true);
    const screen=f.state.outputScreens[0];
    f.state.outputScreens=[];f.state.checkOutputIdentity();
    f.state.outputScreens=[screen];f.state.checkOutputIdentity();
    f.fail();
    assert.equal(f.state.canRetry("current",0,false,"DP-1"),false);
});
test("output replacement during command publication does not start the worker",()=>{
    const f=fixture();f.start("current",0,false);
    Object.defineProperty(f.worker,"command",{set(){
        f.state.outputScreens=[{name:"DP-1"}];
        f.state.checkOutputIdentity();
    }});
    f.state.beginCapture();
    assert.equal(f.state.phase,"idle");
    assert.equal(f.worker.running,false);
});

test("session revocation during initial publication cannot arm a capture",()=>{
    for(const field of ["failedRequest","mode","activeRequest","phase","statusText","remainingSeconds"]){
        const f=fixture(),s=f.state;let value=s[field],armed=true;
        Object.defineProperty(s,field,{get:()=>value,set:v=>{
            value=v;if(!armed)return;armed=false;
            s.sessionAllowed=false;s.revokeCapture();s.sessionAllowed=true;
        }});
        s.startForOutput("current",0,false,"DP-1");
        s.beginCapture();
        assert.equal(s.phase,"idle",field);
        assert.equal(f.worker.running,false,field);
        assert.equal(s.countdown.running,false,field);
        assert.equal(s.settle.running,false,field);
        assert.equal(s.launchGate.attempt,null,field);
    }
});
test("launch-time revocation survives restored state and leaves no armed watchdog",()=>{
    for(const boundary of ["command","phase","launchCheck","deadline"]){
        const f=fixture(),s=f.state;f.start("current",0,false);
        const revoke=()=>{s.sessionAllowed=false;s.revokeCapture();s.sessionAllowed=true;};
        if(boundary==="command" || boundary==="phase"){
            const owner=boundary==="command"?f.worker:s;let value=owner[boundary],armed=true;
            Object.defineProperty(owner,boundary,{get:()=>value,set:v=>{value=v;if(armed){armed=false;revoke();}}});
        }else{
            const timer=s[boundary];
            timer.restart=function(){this.running=true;revoke();};
        }
        s.beginCapture();
        assert.equal(s.phase,"idle",boundary);
        assert.equal(f.worker.running,false,boundary);
        assert.equal(s.launchCheck.running,false,boundary);
        assert.equal(s.deadline.running,false,boundary);
        assert.equal(s.cancellation.running,false,boundary);
    }
});
test("explicit cancellation before child dispatch does not wait for an absent process",()=>{
    const f=fixture(),s=f.state;f.start("full",0,false);
    s.deadline.restart=function(){this.running=true;assert.equal(s.cancel(),true);};
    s.beginCapture();
    assert.equal(s.phase,"idle");
    assert.equal(f.worker.running,false);
    assert.equal(s.failedRequest,null);
    assert.equal(s.deadline.running,false);
    assert.equal(s.cancellation.running,false);
});
test("nested capture and result action are rejected during launch publication",()=>{
    const f=fixture(),s=f.state;let value=s.mode,nested;
    Object.defineProperty(s,"mode",{get:()=>value,set:v=>{
        value=v;nested=[s.startForOutput("full",0,false,"DP-1"),s.runResultAction(["open-path","file","/tmp/x"])];
    }});
    f.start("current",0,false);s.beginCapture();
    assert.deepEqual(nested,[false,false]);
    assert.equal(f.worker.running,true);
    assert.deepEqual(f.worker.command.slice(-4),["capture-wayland","current","false","DP-1"]);
});

test("retry clearing never retargets a new capture to a same-name replacement",()=>{
    const f=fixture(),s=f.state;f.start();f.fail();
    let value=s.failedRequest;
    const original=s.outputScreens[0];
    Object.defineProperty(s,"failedRequest",{get:()=>value,set:v=>{
        value=v;if(!v){s.outputScreens=[{name:"DP-1"}];s.checkOutputIdentity();}
    }});
    assert.equal(s.startForOutput("current",0,false,"DP-1"),false);
    assert.equal(s.phase,"idle");assert.equal(f.worker.running,false);
    s.outputScreens=[original];s.checkOutputIdentity();
    s.beginCapture();assert.equal(f.worker.running,false);
});
test("delayed preparation cancellation does not hide or arm the old request",()=>{
    for(const boundary of ["phase","preparationDeadline"]){
        const f=fixture(),s=f.state;f.start("full",3,false);
        let hides=0;s.hideRequested=()=>{hides++;};
        if(boundary==="phase"){
            let value=s.phase,armed=true;
            Object.defineProperty(s,"phase",{get:()=>value,set:v=>{
                value=v;if(v==="settling"&&armed){armed=false;s.cancel();}
            }});
        }else{
            s.preparationDeadline.restart=function(){this.running=true;s.cancel();};
        }
        s.prepareCapture(true);
        assert.equal(s.phase,"idle");assert.equal(f.worker.running,false);
        assert.equal(s.preparationDeadline.running,false);
        assert.equal(s.settle.running,false);
        assert.equal(hides,boundary==="phase"?0:1);
        assert.equal(s.failedRequest,null);
    }
});
test("pending backend loss is irrevocable even if the backend returns",()=>{
    for(const delay of [0,3]){
        const f=fixture(),s=f.state;f.start("full",delay,false);
        s.available=false;s.captureBackendChanged();s.available=true;
        assert.equal(s.phase,"idle");
        s.prepareCapture(true);s.beginCapture();
        assert.equal(f.worker.running,false);
        assert.equal(s.preparationDeadline.running,false);
    }
});

test("clock publication at dispatch cannot adopt a nested replacement request",()=>{
    const f=fixture(),s=f.state;f.start("full",0,false);
    let value=s.lastClockAt,armed=true,nested=null;
    Object.defineProperty(s,"lastClockAt",{get:()=>value,set:v=>{
        value=v;if(armed){armed=false;s.cancel();nested=s.startForOutput("full",0,false,"DP-1");}
    }});
    s.beginCapture();
    assert.equal(nested,false);
    assert.equal(s.phase,"idle");assert.equal(f.worker.running,false);
    assert.equal(s.remainingSeconds,0);
    assert.equal(s.failedRequest,null);
});
test("output retirement during waiting publication settles once and clears the countdown",()=>{
    const f=fixture(),s=f.state;let value=s.phase,armed=true,completed=0;
    s.completed=()=>{completed++;};
    Object.defineProperty(s,"phase",{get:()=>value,set:v=>{
        value=v;if(v==="waiting"&&armed){armed=false;s.outputScreens=[{name:"DP-1"}];s.checkOutputIdentity();}
    }});
    assert.equal(s.startForOutput("current",3,false,"DP-1"),false);
    assert.equal(s.phase,"idle");assert.equal(s.remainingSeconds,0);
    assert.equal(completed,1);assert.equal(s.countdown.running,false);
    assert.equal(f.worker.running,false);
});

test("capture cancellation, escalation and opener timeout never use an invalid PID",()=>{
    for(const pid of [0,-1,null,undefined,NaN,Infinity,1.5,"1234",2147483648,4294967296]){
        const f=fixture(),s=f.state;
        f.start("full",0,false);s.beginCapture();
        f.worker.processId=pid;
        assert.equal(s.cancel(),true);
        assert.deepEqual(f.worker.kills,[]);
        // Real QProcess keeps running until it actually exits, including
        // when terminate() was requested before PID assignment.
        f.worker.running=true;
        s.trigger("cancellation");
        assert.deepEqual(f.worker.kills,[]);
        f.worker.running=false;
        f.fail();
        assert.equal(s.runResultAction(["open-path","file","/tmp/a"]),true);
        f.opener.processId=pid;
        s.trigger("openDeadline");
        assert.deepEqual(f.opener.kills,[]);
    }
});
test("late started capture and opener preserve the cancellation and timeout",()=>{
    const f=fixture(),s=f.state;
    f.start("full",0,false);s.beginCapture();
    f.worker.processId=0;s.cancel();
    f.worker.running=true;s.trigger("cancellation");
    f.worker.processId=1234;f.worker.running=true;
    s.notify("worker","Started");
    assert.deepEqual(f.worker.kills,[9]);
    f.worker.running=false;f.fail();
    assert.equal(s.runResultAction(["open-path","file","/tmp/a"]),true);
    f.opener.processId=0;s.trigger("openDeadline");
    f.opener.processId=1234;f.opener.running=true;
    s.notify("opener","Started");
    assert.deepEqual(f.opener.kills,[9]);
});
test("late failed launches rearm both actual launch watchdogs",()=>{
    for(const name of ["worker","opener"]){
        const f=fixture(),s=f.state,process=f[name];
        const timer=name==="worker"?"launchCheck":"openLaunchCheck";
        if(name==="worker"){f.start("full",0,false);s.beginCapture();}
        else assert.equal(s.runResultAction(["open-path","file","/tmp/a"]),true);
        s.trigger(timer);process.running=false;s.notify(name,"RunningChanged");
        assert.equal(s[timer].running,true,name);
        s.trigger(timer);
        assert.equal(name==="worker"?s.busy:s.opening,false,name);
    }
});
test("exit and drain before running=false cannot release either process early",()=>{
    for(const name of ["worker","opener"]){
        const f=fixture(),s=f.state,process=f[name];
        const timer=name==="worker"?"resultDrain":"openResultDrain";
        if(name==="worker"){f.start("full",0,false);s.beginCapture();}
        else assert.equal(s.runResultAction(["open-path","file","/tmp/a"]),true);
        process.exitDone=true;process.exitCode=0;process.exitStatus=0;
        s[timer].ticket=process.ticket;
        s.trigger(timer);
        assert.equal(name==="worker"?s.busy:s.opening,true,name);
        process.running=false;s.notify(name,"RunningChanged");
        assert.equal(s[timer].running,true,name);
        s.trigger(timer);
        assert.equal(name==="worker"?s.busy:s.opening,false,name);
    }
});
test("result launch reserves ownership before notifying properties",()=>{
    const f=fixture(),s=f.state;
    let nested=null,armed=true,failed=s.failedRequest;
    Object.defineProperty(s,"failedRequest",{get:()=>failed,set:v=>{
        failed=v;
        if(armed){armed=false;nested=s.runResultAction(["open-path","folder","/tmp/b"]);}
    }});
    assert.equal(s.runResultAction(["open-path","file","/tmp/a"]),true);
    assert.equal(nested,false);
    assert.deepEqual(f.opener.command.slice(-3),["open-path","file","/tmp/a"]);
    assert.equal(f.opener.ticket,1);
});
test("completion cannot admit nested capture or result action during idle publication",()=>{
    const f=fixture(),s=f.state;
    f.start("full",0,false);s.beginCapture();f.worker.running=false;
    let phase=s.phase,nested;
    Object.defineProperty(s,"phase",{get:()=>phase,set:v=>{
        phase=v;
        if(v==="idle")nested=s.runResultAction(["open-path","file","/tmp/old"]);
    }});
    f.fail();
    assert.equal(nested,false);
    assert.equal(s.runResultAction(["open-path","file","/tmp/a"]),true);
    f.opener.running=false;f.opener.reply='{"ok":true}';
    let opening=s.opening,second;
    Object.defineProperty(s,"opening",{get:()=>opening,set:v=>{
        opening=v;
        if(!v)second=s.runResultAction(["open-path","folder","/tmp/b"]);
    }});
    s.finishOpen(0,0);
    assert.equal(second,false);
    assert.equal(s.opening,false);
    assert.equal(s.runResultAction(["open-path","folder","/tmp/b"]),true);
});

test("cancelRequested publication cannot send duplicate termination",()=>{
    const f=fixture(),s=f.state;f.start("full",0,false);s.beginCapture();
    let value=false,once=true,nested;
    Object.defineProperty(s,"cancelRequested",{get:()=>value,set:v=>{
        value=v;if(v&&once){once=false;nested=s.cancel();}
    }});
    assert.equal(s.cancel(),true);
    assert.equal(nested,false);
    assert.deepEqual(f.worker.kills,[15]);
});
test("result request metadata and command have the same immutable snapshot",()=>{
    const f=fixture(),s=f.state,args=["copy-image","/tmp/a"];
    let value=s.failedRequest;
    Object.defineProperty(s,"failedRequest",{get:()=>value,set:v=>{
        value=v;args[0]="open-path";args[1]="/tmp/b";
    }});
    assert.equal(s.runResultAction(args),true);
    assert.equal(f.opener.copyImage,true);
    assert.deepEqual(f.opener.command.slice(-2),["copy-image","/tmp/a"]);
});
test("unpublished result lease ignores stale completion and timeout during openingChanged",()=>{
    const f=fixture(),s=f.state;let opening=false;
    Object.defineProperty(s,"opening",{get:()=>opening,set:v=>{
        opening=v;if(v){s.finishOpen(-1,0);s.trigger("openDeadline",f.opener.ticket);}
    }});
    assert.equal(s.runResultAction(["open-path","file","/tmp/a"]),true);
    assert.equal(s.opening,true);
    assert.equal(f.opener.running,true);
    assert.equal(s.openDeadline.running,true);
});
