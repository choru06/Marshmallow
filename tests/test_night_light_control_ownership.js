// SPDX-License-Identifier: MIT
const fs=require("node:fs"),path=require("node:path"),test=require("node:test"),assert=require("node:assert/strict");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/NightLightState.qml"),"utf8");
function fixture(){
    const calls=[],later=[];
    const s={helperGate:{pending:false,launching:false,retiring:false,stopSignal:0,started:false,startExpired:false,settling:false},controlGate:{launching:false,finishing:false,expired:false,ownedHelper:false,dispatched:false},destroying:false,settings:{enabled:true},desired:4000,
        stopProbe(){},
        supported:true,backend:"hyprsunset",liveAdjust:true,programs:{hyprctl:"hyprctl"},applied:0,
        external:false,attachTried:false,gaveUp:false,failures:0,message:"",phase:"off",helperStopping:false,helperReady:false,
        helper:{running:false},retryTimer:{running:false,stop(){}},
        control:{running:false,purpose:"",kelvin:0,exitCode:-1,command:[],processId:1234,signal(n){calls.push(["control-signal",n]);}},
        controlDeadline:{restart(){},stop(){}},
        Logic:{hyprctlCommand:(_program,k)=>["hyprctl",k]},
        Qt:{callLater(fn){later.push(fn);}},
        startHelper(k){calls.push(["helper",k]);this.helper.running=true;},
        stopHelper(){calls.push(["stop"]);this.helperStopping=true;}};
    let running=false;
    Object.defineProperty(s.control,"running",{configurable:true,get:()=>running,set:v=>{running=v;if(v)calls.push(["control",s.control.kelvin]);}});
    const names=["controlPending","reconcile","runControl","finishControl","helperPending","signalProcess","controlTimedOut","controlStarted"].filter(n=>source.includes("    function "+n+"("));
    const fns=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6);}).join("\n");
    Object.assign(s,new Function("s","with(s){"+fns+";return {"+names.join(",")+"}}")(s));
    s.calls=calls;s.flush=()=>{let count=0;while(later.length){if(++count>30)throw Error("unbounded callback loop");later.shift()();}};
    return s;
}
function during(obj,key,fn){
    let value=obj[key],once=false;
    Object.defineProperty(obj,key,{get:()=>value,set:next=>{value=next;if(!once){once=true;fn();}}});
}
test("successful external attach remains owned until off reconciliation",()=>{
    const s=fixture();s.reconcile();
    s.control.exitCode=0;s.control.running=false;
    s.settings={enabled:false};s.desired=0;s.reconcile();
    assert.equal(s.control.purpose,"attach");
    assert.equal(s.calls.length,1);
    s.finishControl();s.flush();
    assert.equal(s.external,true);
    assert.equal(s.applied,4000);
    assert.deepEqual(s.calls,[["control",4000],["control",0]]);
    s.control.exitCode=0;s.control.running=false;s.finishControl();s.flush();
    assert.equal(s.applied,0);assert.equal(s.phase,"off");
});
test("temperature change in exited-but-not-retired gap cannot spawn a competing helper",()=>{
    const s=fixture();s.reconcile();s.control.exitCode=0;s.control.running=false;
    s.desired=3000;s.reconcile();
    assert.deepEqual(s.calls,[["control",4000]]);
    s.finishControl();s.flush();
    assert.deepEqual(s.calls,[["control",4000],["control",3000]]);
    assert.equal(s.control.purpose,"set");
});
test("reentry during command publication cannot launch another helper",()=>{
    const s=fixture();during(s.control,"purpose",()=>s.reconcile());s.reconcile();
    assert.deepEqual(s.calls,[["control",4000]]);
    assert.equal(s.control.purpose,"attach");
});
test("reentry during completion cannot overwrite the old command's ownership",()=>{
    const s=fixture();s.reconcile();s.control.exitCode=0;s.control.running=false;
    s.desired=3000;during(s,"external",()=>s.reconcile());s.finishControl();s.flush();
    assert.deepEqual(s.calls,[["control",4000],["control",3000]]);
    assert.equal(s.control.purpose,"set");assert.equal(s.applied,4000);
});
test("a failed attach still starts exactly one owned helper",()=>{
    const s=fixture();s.reconcile();s.control.exitCode=1;s.control.running=false;s.finishControl();s.flush();
    assert.deepEqual(s.calls,[["control",4000],["helper",4000]]);
    assert.equal(s.control.purpose,"");
});

test("publishing attachTried cannot start a helper before attach reservation",()=>{
    const s=fixture();during(s,"attachTried",()=>s.reconcile());s.reconcile();
    assert.deepEqual(s.calls,[["control",4000]]);
    assert.equal(s.control.purpose,"attach");
});

function helperFixture(){
    const s=fixture();
    s.backend="gammastep";s.liveAdjust=false;s.programs.gammastep="gammastep";
    s.helperTemperature=0;s.helperStarted=0;s.helperReady=false;
    const timer=()=>({running:false,interval:0,restart(){this.running=true},stop(){this.running=false}});
    s.settle=timer();s.stopDeadline=timer();s.retryTimer=timer();
    s.choice={liveAdjust:false};s.runDetached=()=>{};s.Logic.helperCommand=(_role,_program,k)=>["gammastep",String(k)];
    s.Logic.maxRestarts=4;s.Logic.restartDelay=n=>2000*2**(n-1);
    let running=false;
    s.helper={command:[],processId:1234,signal(n){s.calls.push(["signal",n]);}};
    Object.defineProperty(s.helper,"running",{configurable:true,get:()=>running,set:v=>{running=v;if(v)s.calls.push(["helper",Number(s.helper.command[1])]);}});
    const names=["helperPending","startHelper","stopHelper","helperExited","giveUp","helperTimedOut","helperStartedProcess","settleHelper","shutdown"].filter(n=>source.includes("    function "+n+"("));
    const fns=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6);}).join("\n");
    Object.assign(s,new Function("s","with(s){"+fns+";return {"+names.join(",")+"}}")(s));
    return s;
}
test("an exited helper must retire before reconcile can dispatch another",()=>{
    const s=helperFixture();s.reconcile();
    s.helper.running=false;s.reconcile();
    assert.deepEqual(s.calls,[["helper",4000]]);
    s.helperExited();s.flush();
    assert.equal(s.failures,1);assert.equal(s.retryTimer.running,true);
    assert.equal(s.helper.running,false);
});
test("retirement observers cannot bypass the crash backoff",()=>{
    const s=helperFixture();s.reconcile();
    s.helper.running=false;s.applied=4000;
    during(s,"applied",()=>s.reconcile());
    s.helperExited();s.flush();
    assert.deepEqual(s.calls,[["helper",4000]]);
    assert.equal(s.failures,1);assert.equal(s.retryTimer.running,true);
});
test("launch publication cannot start two helpers",()=>{
    const s=helperFixture();during(s,"phase",()=>s.reconcile());s.reconcile();
    assert.deepEqual(s.calls,[["helper",4000]]);
});
test("disable during helper launch does not dispatch a stale filter",()=>{
    const s=helperFixture();during(s,"phase",()=>{s.settings={enabled:false};s.desired=0;s.reconcile()});s.reconcile();s.flush();
    assert.deepEqual(s.calls,[]);
    assert.equal(s.helper.running,false);assert.equal(s.phase,"off");
});
test("synchronous stop completion cannot rearm an old stop deadline",()=>{
    const s=helperFixture();s.reconcile();s.desired=0;
    s.helper.signal=n=>{s.calls.push(["signal",n]);s.helper.running=false;s.helperExited()};
    s.stopHelper();s.flush();
    assert.equal(s.stopDeadline.running,false);assert.equal(s.helper.running,false);
    assert.deepEqual(s.calls,[["helper",4000],["signal",15]]);
});
test("duplicate exit callbacks do not consume another crash budget",()=>{
    const s=helperFixture();s.reconcile();s.helper.running=false;s.helperExited();s.helperExited();
    assert.equal(s.failures,1);assert.equal(s.retryTimer.running,true);
});
test("expected helper stop preserves the retry budget and restarts with the current temperature",()=>{
    const s=helperFixture();s.reconcile();s.helperReady=true;s.desired=3000;
    s.reconcile();assert.equal(s.helperStopping,true);
    s.helper.running=false;s.helperExited();s.flush();
    assert.deepEqual(s.calls,[["helper",4000],["signal",15],["helper",3000]]);
    assert.equal(s.failures,0);assert.equal(s.retryTimer.running,false);
});

test("pre-PID helper stop never sends a process group signal",()=>{
    const s=helperFixture();s.reconcile();s.desired=0;s.helper.processId=0;
    s.stopHelper();
    assert.deepEqual(s.calls,[["helper",4000]]);
    assert.equal(s.helper.running,false);
});
test("late helper start after cancellation receives child-only termination",()=>{
    const s=helperFixture();s.reconcile();s.desired=0;s.helper.processId=0;
    // QProcess may remain in Starting after terminate was requested.
    Object.defineProperty(s.helper,"running",{get:()=>true,set:()=>{}});
    s.stopHelper();assert.deepEqual(s.calls,[["helper",4000]]);
    s.helper.processId=1234;
    if(s.helperStartedProcess)s.helperStartedProcess();
    assert.deepEqual(s.calls,[["helper",4000],["signal",15]]);
});
test("pre-PID escalation stays deferred until child PID is valid",()=>{
    const s=helperFixture();s.reconcile();s.desired=0;s.helper.processId=0;
    Object.defineProperty(s.helper,"running",{get:()=>true,set:()=>{}});
    s.stopHelper();
    if(s.helperTimedOut)s.helperTimedOut();else s.helper.signal(9);
    assert.deepEqual(s.calls,[["helper",4000]]);
    s.helper.processId=1234;
    if(s.helperStartedProcess)s.helperStartedProcess();
    assert.deepEqual(s.calls,[["helper",4000],["signal",9]]);
});
test("control timeout never signals an invalid PID and handles late start",()=>{
    const s=fixture();s.reconcile();s.control.processId=0;
    Object.defineProperty(s.control,"running",{get:()=>true,set:()=>{}});
    if(s.controlTimedOut)s.controlTimedOut();else s.control.signal(9);
    assert.deepEqual(s.calls,[["control",4000]]);
    s.control.processId=1234;
    if(s.controlStarted)s.controlStarted();
    assert.deepEqual(s.calls,[["control",4000],["control-signal",9]]);
});
test("shutdown never signals a pre-PID helper",()=>{
    const s=helperFixture();s.reconcile();s.helper.processId=0;s.shutdown();
    assert.deepEqual(s.calls,[["helper",4000]]);
    assert.equal(s.destroying,true);assert.equal(s.helper.running,false);
});
test("signal helper rejects nonpositive, malformed and out-of-range PIDs",()=>{
    const s=helperFixture();
    for(const pid of [null,undefined,0,-1,NaN,Infinity,"1234",1.5,2147483648]){
        s.helper.running=true;s.calls.length=0;s.helper.processId=pid;
        if(s.signalProcess)s.signalProcess(s.helper,9);else s.helper.signal(9);
        assert.deepEqual(s.calls,[]);assert.equal(s.helper.running,false);
    }
    s.helper.running=true;s.calls.length=0;s.helper.processId=1234;
    if(s.signalProcess)s.signalProcess(s.helper,9);else s.helper.signal(9);
    assert.deepEqual(s.calls,[["signal",9]]);
});

test("shutdown during control publication cannot dispatch a new filter",()=>{
    const s=helperFixture();s.backend="hyprsunset";s.liveAdjust=true;
    during(s.control,"purpose",()=>s.shutdown());s.reconcile();s.flush();
    assert.deepEqual(s.calls,[]);assert.equal(s.control.running,false);
    assert.equal(s.control.purpose,"");assert.equal(s.applied,0);
});
test("shutdown during control deadline arming cancels the reserved launch",()=>{
    const s=helperFixture();s.backend="hyprsunset";s.liveAdjust=true;
    let armed=false;
    s.controlDeadline.restart=()=>{armed=true;s.shutdown();};
    s.controlDeadline.stop=()=>{armed=false;};
    s.reconcile();s.flush();
    assert.deepEqual(s.calls,[]);assert.equal(s.control.purpose,"");
    assert.equal(armed,false);
});

function ownedLiveControlFixture() {
    const s=helperFixture();
    s.backend="hyprsunset";s.liveAdjust=true;s.programs.hyprsunset="hyprsunset";
    s.attachTried=true;
    s.reconcile();s.flush();
    s.helperReady=true;s.applied=4000;s.phase="on";
    s.desired=3000;
    return s;
}

for (const retireFirst of [false,true]) {
    test("owned helper exit cannot become an external attach (retire first: "+retireFirst+")",()=>{
        const s=ownedLiveControlFixture();s.reconcile();
        assert.deepEqual(s.calls,[["helper",4000],["control",3000]]);
        s.helper.running=false;
        if(retireFirst)s.helperExited();
        s.control.exitCode=0;s.control.running=false;s.finishControl();
        if(!retireFirst)s.helperExited();
        s.flush();
        assert.equal(s.external,false);assert.equal(s.applied,0);
        assert.equal(s.failures,1);assert.equal(s.retryTimer.running,true);
        s.retryTimer.stop();s.reconcile();
        assert.deepEqual(s.calls,[["helper",4000],["control",3000],["helper",3000]]);
    });
}

test("failed owned control after helper exit preserves the crash retry path",()=>{
    const s=ownedLiveControlFixture();s.reconcile();
    s.helper.running=false;s.helperExited();
    s.control.exitCode=1;s.control.running=false;s.finishControl();s.flush();
    assert.equal(s.attachTried,true);assert.equal(s.failures,1);
    s.retryTimer.stop();s.reconcile();
    assert.deepEqual(s.calls,[["helper",4000],["control",3000],["helper",3000]]);
});

test("helper exit during control publication cancels dispatch to the retired owner",()=>{
    const s=ownedLiveControlFixture();
    during(s.control,"purpose",()=>{s.helper.running=false;s.helperExited()});
    s.reconcile();s.flush();
    assert.deepEqual(s.calls,[["helper",4000]]);
    assert.equal(s.control.purpose,"");assert.equal(s.retryTimer.running,true);
    assert.equal(s.external,false);assert.equal(s.applied,0);
});

for (const field of ["purpose","command"]) {
    test("final helper crash during "+field+" publication keeps terminal failure visible",()=>{
        const s=ownedLiveControlFixture();
        s.failures=s.Logic.maxRestarts;
        let armed=0;
        s.controlDeadline.restart=()=>{armed++};
        during(s.control,field,()=>{s.helper.running=false;s.helperExited()});
        s.reconcile();s.flush();
        assert.equal(s.gaveUp,true);
        assert.equal(s.failures,s.Logic.maxRestarts+1);
        assert.equal(s.phase,"failed");
        assert.equal(s.retryTimer.running,false);
        assert.equal(s.applied,0);assert.equal(s.external,false);
        assert.equal(s.control.purpose,"");assert.equal(armed,0);
        assert.deepEqual(s.calls,[["helper",4000]]);
    });
}

for (const field of ["attachTried", "purpose", "command", "phase", "deadline"]) {
    test("disable during control " + field + " does not dispatch stale warmth",()=>{
        const s=fixture();
        let armed=false;
        const disable=()=>{s.settings={enabled:false};s.desired=0;s.reconcile();};
        s.controlDeadline.restart=()=>{armed=true;if(field==="deadline")disable();};
        s.controlDeadline.stop=()=>{armed=false;};
        if(field!=="deadline")during(["purpose","command"].includes(field)?s.control:s,field,disable);
        s.reconcile();s.flush();
        assert.deepEqual(s.calls,[]);
        assert.equal(s.control.purpose,"");assert.equal(s.control.running,false);
        assert.equal(s.attachTried,false);assert.equal(armed,false);
        assert.equal(s.phase,"off");
    });
}

test("changed attach temperature is retried as an attach, not a competing helper",()=>{
    const s=fixture();
    during(s.control,"command",()=>{s.desired=3000;s.reconcile();});
    s.reconcile();s.flush();
    assert.deepEqual(s.calls,[["control",3000]]);
    assert.equal(s.control.purpose,"attach");
    assert.equal(s.helper.running,false);
});

test("changed hyprctl program cannot dispatch the old command",()=>{
    const s=fixture();
    s.Logic.hyprctlCommand=(program,k)=>[program,k];
    during(s.control,"command",()=>{s.programs={hyprctl:"new-hyprctl"};s.reconcile();});
    s.reconcile();s.flush();
    assert.deepEqual(s.control.command,["new-hyprctl",4000]);
    assert.deepEqual(s.calls,[["control",4000]]);
    assert.equal(s.control.purpose,"attach");
});

test("canceled live write is not treated as a failed write against an owned helper",()=>{
    const s=ownedLiveControlFixture();
    during(s.control,"purpose",()=>{s.desired=4000;s.reconcile();});
    s.reconcile();s.flush();
    assert.deepEqual(s.calls,[["helper",4000]]);
    assert.equal(s.helper.running,true);assert.equal(s.helperStopping,false);
    assert.notEqual(s.controlBroken,true);assert.equal(s.control.purpose,"");
    assert.equal(s.applied,4000);assert.equal(s.phase,"on");
});

test("external identity canceled by a renewed request does not flash neutral",()=>{
    const s=fixture();s.external=true;s.applied=4000;s.phase="on";s.desired=0;
    during(s.control,"purpose",()=>{s.desired=4000;s.reconcile();});
    s.reconcile();s.flush();
    assert.deepEqual(s.calls,[]);assert.equal(s.control.purpose,"");
    assert.equal(s.external,true);assert.equal(s.applied,4000);
});

test("backend change during attach dispatch uses only the replacement backend",()=>{
    const s=helperFixture();s.backend="hyprsunset";s.liveAdjust=true;
    during(s.control,"command",()=>{s.backend="gammastep";s.liveAdjust=false;s.reconcile();});
    s.reconcile();s.flush();
    assert.deepEqual(s.calls,[["helper",4000]]);
    assert.equal(s.attachTried,false);assert.equal(s.control.purpose,"");
});

test("unsupported backend still neutralizes an already applied external filter",()=>{
    const s=fixture();s.supported=false;s.backend="";s.liveAdjust=false;
    s.external=true;s.applied=4000;s.desired=0;
    s.reconcile();s.flush();
    assert.deepEqual(s.calls,[["control",0]]);assert.equal(s.control.purpose,"set");
});

test("an actual synchronous launch failure still consumes its result",()=>{
    const s=fixture();
    Object.defineProperty(s.control,"running",{get:()=>false,set:v=>{if(v)s.calls.push(["control",s.control.kelvin]);}});
    s.reconcile();s.flush();
    assert.deepEqual(s.calls,[["control",4000],["helper",4000]]);
    assert.equal(s.control.purpose,"");
});

test("synchronous retirement during dispatched control shutdown clears its reservation",()=>{
    const s=helperFixture();s.backend="hyprsunset";s.liveAdjust=true;
    let armed=false;
    s.controlDeadline.restart=()=>{armed=true;};
    s.controlDeadline.stop=()=>{armed=false;};
    Object.defineProperty(s.control,"running",{get:()=>false,set:v=>{if(v)s.shutdown();}});
    s.reconcile();s.flush();
    assert.equal(s.destroying,true);assert.equal(s.control.purpose,"");
    assert.equal(s.control.running,false);assert.equal(armed,false);
});

function probeFixture() {
    const calls=[], later=[];
    const probeLogic=fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/NightLightLogic.js"),"utf8");
    const Logic=new Function(probeLogic.replace(/^\.pragma library\s*/m, "")+"\nreturn {probeCommand,parseProbe,hyprctlCommand};")();
    const s={Quickshell:{env(){return null;}},standalone:true,compositor:"hyprland",destroying:false,installed:null,
        programs:{hyprsunset:"hyprsunset",hyprctl:"hyprctl",gammastep:"gammastep",wlsunset:"wlsunset"},
        probeGate:{active:false,launching:false,expired:false,finishing:false,output:"",exitOk:false},
        Logic,backend:"",choice:{liveAdjust:false},helper:{running:false},applied:0,external:false,
        retryTimer:{stop(){}},settle:{stop(){}},runDetached(){throw Error("unexpected detached command");},
        Qt:{callLater(fn){if(!later.includes(fn))later.push(fn);}},
        probeDeadline:{running:false,restart(){this.running=true;},stop(){this.running=false;}}};
    s.night=s;
    let running=false;
    s.prober={command:[],processId:1234,signal(n){calls.push(["signal",n]);}};
    Object.defineProperty(s.prober,"running",{get:()=>running,set:value=>{
        if(value&&!running){running=true;calls.push(["launch"]);}
        else if(!value&&running)calls.push(["terminate"]);
    }});
    const names=["probe","probeOutput","probeExited","finishProbe","probeTimedOut","probeStarted","stopProbe","signalProcess","shutdown"]
        .filter(n=>source.includes("    function "+n+"("));
    const fns=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6);}).join("\n");
    Object.assign(s,new Function("s","with(s){"+fns+";return {"+names.join(",")+"}}")(s));
    const process=source.slice(source.indexOf('        objectName: "nightLightProbe"'),source.indexOf("    Component.onCompleted: if (autoProbe"));
    function handler(name,args=[]){
        const m=process.match(new RegExp("on"+name+": ([^\\n]+)"));
        if(!m)return ()=>{};
        let body=m[1];
        if(name==="StreamFinished")body=body.replace(/\s*}\s*$/, "");
        if(body.includes("=>"))body="("+body+")("+args.join(",")+");";
        return (...values)=>new Function("scope",...args,"with(scope){"+body+"}")(s,...values);
    }
    const output=handler("StreamFinished",["text"]),exit=handler("Exited",["exitCode","exitStatus"]),
        runningChanged=handler("RunningChanged"),started=handler("Started"),timeout=handler("Triggered");
    s.running=false;
    s.calls=calls;
    s.flush=()=>{let count=0;while(later.length){if(++count>30)throw Error("unbounded callbacks");later.shift()();}};
    s.end=(text,code=0,status=0,afterOutput=()=>{})=>{
        // Quickshell clears its QProcess before ending the stdout stream,
        // then emits exited and runningChanged, in that order.
        running=false;s.running=false;
        output(text);afterOutput();exit(code,status);runningChanged();s.flush();
    };
    s.failStart=()=>{running=false;s.running=false;runningChanged();s.flush();};
    s.timeout=()=>{s.probeDeadline.running=false;timeout();s.flush();};
    s.started=started;
    return s;
}
const hyprProbe="[true,true,false,false]", gammaProbe="[false,false,true,false]";
const hyprInstalled={hyprsunset:true,hyprctl:true,gammastep:false,wlsunset:false};
const gammaInstalled={hyprsunset:false,hyprctl:false,gammastep:true,wlsunset:false};
test("repeated probe and output observers cannot replace an active probe",()=>{
    const s=probeFixture();assert.equal(s.probe(),true);
    assert.equal(s.probe(),false);
    assert.deepEqual(s.calls,[["launch"]]);
    s.end(hyprProbe,0,0,()=>{
        assert.equal(s.installed,undefined);assert.equal(s.probe(),false);
    });
    assert.deepEqual(s.installed,hyprInstalled);
    assert.equal(s.probe(),true);
});
test("timed out probe cannot publish late successful stdout or admit a retry early",()=>{
    const s=probeFixture();s.probe();s.timeout();
    assert.equal(s.installed,null);assert.equal(s.probe(),false);
    s.end(hyprProbe);
    assert.equal(s.installed,null);
    assert.equal(s.probe(),true);
    s.end(gammaProbe);
    assert.deepEqual(s.installed,gammaInstalled);
});
test("nonzero exit or crash cannot publish even syntactically valid probe output",()=>{
    for(const [code,status] of [[1,0],[0,1]]){
        const s=probeFixture();s.probe();s.end(hyprProbe,code,status);
        assert.equal(s.installed,null);
    }
});
test("probe completion retires reservation only after notifying installed",()=>{
    const s=probeFixture();s.probe();
    during(s,"installed",()=>assert.equal(s.probe(),false));
    s.end(hyprProbe);
    assert.deepEqual(s.calls,[["launch"]]);
});
test("reentry from pending publication cannot launch a second probe",()=>{
    const s=probeFixture();
    during(s,"installed",()=>assert.equal(s.probe(),false));
    assert.equal(s.probe(),true);
    assert.deepEqual(s.calls,[["launch"]]);
});
test("probe timeout before PID never signals process group and late start is killed",()=>{
    const s=probeFixture();s.probe();s.prober.processId=0;s.timeout();
    assert.deepEqual(s.calls,[["launch"],["terminate"]]);
    s.prober.processId=1234;s.started();
    assert.deepEqual(s.calls.slice(-1),[["signal",9]]);
    s.end(hyprProbe);assert.equal(s.installed,null);
});
test("shutdown retires active probe and late completion cannot publish or restart",()=>{
    const s=probeFixture();s.probe();s.shutdown();
    assert.deepEqual(s.calls,[["launch"],["signal",9]]);
    assert.equal(s.probeDeadline.running,false);
    s.end(hyprProbe);
    assert.equal(s.installed,undefined);assert.equal(s.probe(),false);
});
test("failed startup without stdout retires pending probe as unavailable",()=>{
    const s=probeFixture();s.probe();s.failStart();
    assert.equal(s.installed,null);assert.equal(s.probe(),true);
});
test("normal probe publishes a validated result and disarms deadline",()=>{
    const s=probeFixture();s.probe();s.end(hyprProbe);
    assert.deepEqual(s.installed,hyprInstalled);assert.equal(s.probeDeadline.running,false);
});
test("shutdown during probe launch cancels before dispatch",()=>{
    const s=probeFixture();
    during(s,"installed",()=>s.shutdown());
    assert.equal(s.probe(),false);s.flush();
    assert.deepEqual(s.calls,[]);assert.equal(s.probeDeadline.running,false);
});
test("timeout publication observer can shut down without signalling twice",()=>{
    const s=probeFixture();s.probe();
    during(s,"installed",()=>s.shutdown());s.timeout();
    assert.deepEqual(s.calls,[["launch"],["signal",9]]);
    s.end(hyprProbe);assert.equal(s.installed,null);
});

function shutdownControlFixture(){
    const s=helperFixture();s.backend="hyprsunset";s.liveAdjust=true;s.choice.liveAdjust=true;
    s.runDetached=command=>s.calls.push(["detached",command]);
    return s;
}
for(const boundary of ["deferred","external","applied","phase"]){
    test("shutdown at "+boundary+" cannot lose a completed external write or republish it",()=>{
        const s=shutdownControlFixture();s.reconcile();
        s.control.exitCode=0;s.control.running=false;
        if(boundary==="deferred")s.shutdown();
        else during(s,boundary,()=>s.shutdown());
        s.finishControl();s.flush();
        assert.equal(s.destroying,true);
        assert.equal(s.applied,0);
        assert.notEqual(s.phase,"on");
        assert.equal(s.control.purpose,"");
        assert.deepEqual(s.calls,[["control",4000],["detached",["hyprctl",0]]]);
        s.shutdown();s.finishControl();s.flush();
        assert.equal(s.calls.length,2);
    });
}
test("shutdown does not reset an unattempted or failed external attach",()=>{
    for(const code of [1,-1]){
        const s=shutdownControlFixture();s.reconcile();
        s.control.exitCode=code;s.control.running=false;s.shutdown();s.finishControl();s.flush();
        assert.deepEqual(s.calls,[["control",4000]]);
        assert.equal(s.applied,0);
    }
    const s=shutdownControlFixture();
    s.control.exitCode=0;s.control.kelvin=4000;
    during(s.control,"purpose",()=>s.shutdown());
    s.reconcile();s.flush();
    assert.deepEqual(s.calls,[]);
    assert.equal(s.applied,0);
});
test("successful external identity before shutdown needs no second reset",()=>{
    const s=shutdownControlFixture();s.external=true;s.applied=4000;s.desired=0;s.reconcile();
    s.control.exitCode=0;s.control.running=false;
    s.shutdown();s.finishControl();s.flush();
    assert.equal(s.applied,0);
    assert.deepEqual(s.calls,[["control",0]]);
});

function settleTick(s) {
    s.night=s;
    const timer=source.slice(source.indexOf("    Timer {\n        id: settle"),source.indexOf("    Timer {\n        id: stopDeadline"));
    const start=timer.indexOf("        onTriggered: ")+21;
    const rest=timer.slice(start);
    const body=rest.startsWith("{")?rest.slice(1,rest.indexOf("\n        }")):rest.split("\n")[0];
    s.settle.running=false;
    new Function("s","with(s){"+body+"}")(s);
}
test("helper launch deadline without started cannot publish a pre-PID filter",()=>{
    const s=helperFixture();s.helper.processId=0;s.reconcile();
    settleTick(s);s.flush();
    assert.equal(s.applied,0);assert.equal(s.helperReady,false);
    assert.deepEqual(s.calls,[["helper",4000]]);
    assert.equal(s.helper.running,false);assert.equal(s.failures,1);
    assert.equal(s.retryTimer.running,true);
});
test("a PID without started is still not proof of an active filter",()=>{
    const s=helperFixture();s.reconcile();
    settleTick(s);
    assert.equal(s.applied,0);assert.equal(s.helperReady,false);
    assert.deepEqual(s.calls,[["helper",4000],["signal",9]]);
    s.helper.running=false;s.helperExited();s.flush();
    assert.equal(s.failures,1);assert.equal(s.retryTimer.running,true);
});
test("started arms a new full settle interval, then publishes normally",()=>{
    const s=helperFixture();s.reconcile();
    assert.equal(s.settle.interval,8000);
    s.helperStartedProcess();
    assert.equal(s.settle.interval,1500);assert.equal(s.settle.running,true);
    assert.equal(s.helperReady,false);assert.equal(s.applied,0);
    settleTick(s);s.flush();
    assert.equal(s.helperReady,true);assert.equal(s.applied,4000);assert.equal(s.phase,"on");
    assert.deepEqual(s.calls,[["helper",4000]]);
});
test("late started after pre-PID startup deadline is killed without publication",()=>{
    const s=helperFixture();s.reconcile();s.helper.processId=0;
    Object.defineProperty(s.helper,"running",{get:()=>true,set:()=>{}});
    settleTick(s);assert.deepEqual(s.calls,[["helper",4000]]);
    s.helper.processId=1234;s.helperStartedProcess();
    assert.deepEqual(s.calls,[["helper",4000],["signal",9]]);
    assert.equal(s.helperReady,false);assert.equal(s.applied,0);
});
test("shutdown while settling cannot republish an active filter",()=>{
    const s=helperFixture();s.reconcile();s.helperStartedProcess();
    during(s,"applied",()=>s.shutdown());
    settleTick(s);s.flush();
    assert.equal(s.destroying,true);assert.equal(s.applied,0);
    assert.equal(s.phase,"off");assert.equal(s.helperReady,false);
});
test("retired settle callback cannot claim a helper that is stopping",()=>{
    const s=helperFixture();s.reconcile();s.helperStartedProcess();
    s.desired=0;s.reconcile();assert.equal(s.helperStopping,true);
    settleTick(s);s.flush();
    assert.equal(s.applied,0);assert.equal(s.helperReady,false);
    assert.deepEqual(s.calls,[["helper",4000],["signal",15]]);
});

test("post-reload deferred helper reservation survives until actual start or deadline",()=>{
    const s=helperFixture();let requested=false;
    Object.defineProperty(s.helper,"running",{get:()=>false,set:v=>{requested=v;}});
    s.reconcile();s.flush();
    assert.equal(requested,true);assert.equal(s.helperGate.pending,true);
    assert.equal(s.failures,0);assert.equal(s.settle.running,true);
    settleTick(s);s.flush();
    assert.equal(requested,false);assert.equal(s.helperGate.pending,false);
    assert.equal(s.failures,1);assert.equal(s.retryTimer.running,true);
});
test("shutdown cancels the post-reload target even without a QProcess",()=>{
    const s=helperFixture();let requested=false;
    Object.defineProperty(s.helper,"running",{get:()=>false,set:v=>{requested=v;}});
    s.reconcile();s.shutdown();s.flush();
    assert.equal(requested,false);assert.equal(s.applied,0);
    assert.deepEqual(s.calls,[]);
});

test("disabling a deferred helper cancels its launch without charging the retry budget",()=>{
    const s=helperFixture();let requested=false;
    Object.defineProperty(s.helper,"running",{get:()=>false,set:v=>{requested=v;}});
    s.reconcile();s.flush();
    s.settings={enabled:false};s.desired=0;s.reconcile();s.flush();
    assert.equal(requested,false);assert.equal(s.helperGate.pending,false);
    assert.equal(s.applied,0);assert.equal(s.phase,"off");
    assert.equal(s.failures,0);assert.equal(s.retryTimer.running,false);
});
