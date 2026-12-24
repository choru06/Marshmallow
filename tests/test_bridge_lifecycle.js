// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/BridgeProcess.qml"),"utf8");

function fixture(){
    const timer=()=>({running:true,stop(){this.running=false},restart(){this.running=true}});
    const results=[],callbacks=[],signals=[];
    const s={active:true,timedOut:false,completionGate:{busy:false,launching:false,environmentDirty:true},
        worker:{ticket:1,running:true,processId:0,signaledPid:0,reply:"",exitDone:false,
            environment:{PAYLOAD:"private"},signal(number){signals.push([this.processId,number]);}},
        environmentCarrier:{createObject:(_,props)=>({environment:props.environment||{},destroy(){}})},
        launchCheck:timer(),deadline:timer(),drain:timer(),finished(result){results.push(result)},
        Qt:{callLater(callback){callbacks.push(callback)}}};
    s.request=s;
    const names=["setEnvironment","complete","checkLaunch","workerStateChanged","terminateTimedOut","expire"];
    const functions=names.filter(n=>source.includes("    function "+n+"(")).map(n=>{
        const i=source.indexOf("    function "+n+"(");
        return source.slice(i,source.indexOf("\n    }",i)+6);
    }).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+
        names.filter(n=>source.includes("    function "+n+"(")).join(",")+"};}")(s));
    const oldBody=source.slice(source.indexOf("id: deadline")).match(/onTriggered: \{([\s\S]*?)\n        \}/);
    const invokeOld=oldBody?new Function("s","with(s){"+oldBody[1]+"}"):null;
    return {s,results,signals,flush(){while(callbacks.length)callbacks.shift()()},
        deadline(){if(s.expire)s.expire(s.worker.ticket);else invokeOld(s)},
        changed(){if(s.workerStateChanged)s.workerStateChanged(s.worker.ticket)}};
}
test("a failed startup after the launch watchdog releases the request without waiting for its execution deadline",()=>{
    const f=fixture(),s=f.s;
    s.checkLaunch();
    assert.equal(f.results.length,0);
    s.worker.running=false;
    f.changed();f.flush();
    assert.deepEqual(f.results,[{ok:false,error:"process-exit"}]);
    assert.deepEqual(s.worker.environment,{});
    assert.equal(s.active,false);
});
test("timeout before PID allocation cannot kill the process group, but late start is killed",()=>{
    for(const pid of [0,null,-1,undefined,NaN,Infinity,1.5,"1"]){
        const f=fixture(),s=f.s;
        s.worker.processId=pid;
        let running=true,stops=0;
        Object.defineProperty(s.worker,"running",{get:()=>running,set:v=>{if(v)running=true;else stops++}});
        f.deadline();
        assert.deepEqual(f.signals,[]);
        assert.equal(stops,1);
        assert.equal(s.active,true);
        s.worker.processId=1234;
        f.changed();
        assert.deepEqual(f.signals,[[1234,9]]);
        running=false;
        s.worker.exitDone=true;s.worker.resultCode=9;s.worker.resultStatus=1;
        s.complete(s.worker.ticket,9,1);
        assert.deepEqual(f.results,[{ok:false,error:"timeout"}]);
        assert.equal(s.active,false);
    }
});
test("timed-out start failure with no exit signal reports timeout exactly once",()=>{
    const f=fixture(),s=f.s;
    f.deadline();
    s.worker.running=false;
    f.changed();f.changed();f.flush();
    assert.deepEqual(f.results,[{ok:false,error:"timeout"}]);
    assert.deepEqual(f.signals,[]);
    assert.equal(s.active,false);
});
test("normal positive-PID timeout still waits for exit and preserves timeout precedence",()=>{
    const f=fixture(),s=f.s;
    s.worker.processId=2345;s.worker.reply='{"ok":true}';
    f.deadline();
    assert.deepEqual(f.signals,[[2345,9]]);
    assert.equal(s.active,true);
    assert.equal(f.results.length,0);
    s.worker.running=false;s.worker.exitDone=true;s.worker.resultCode=9;s.worker.resultStatus=1;
    s.complete(s.worker.ticket,9,1);
    assert.deepEqual(f.results,[{ok:false,error:"timeout"}]);
});
test("a queued running-change callback preserves ordinary exit evidence and ignores a newer generation",()=>{
    const f=fixture(),s=f.s;
    s.worker.running=false;
    f.changed();
    s.worker.exitDone=true;
    f.flush();
    assert.equal(f.results.length,0);
    s.worker.reply='{"ok":true,"value":"committed"}';
    s.worker.resultCode=0;s.worker.resultStatus=0;
    s.complete(1,0,0);
    assert.deepEqual(f.results,[{ok:true,value:"committed"}]);
    s.active=true;s.worker.ticket=2;s.worker.exitDone=false;
    f.changed();
    s.worker.ticket=3;
    f.flush();
    assert.equal(s.active,true);
    assert.equal(f.results.length,1);
});
test("timeout publication cannot target a replacement request",()=>{
    const f=fixture(),s=f.s;
    let expired=false;
    Object.defineProperty(s,"timedOut",{get:()=>expired,set:v=>{
        expired=v;
        if(v){s.worker.ticket++;s.worker.processId=3456;expired=false;}
    }});
    f.deadline();
    assert.deepEqual(f.signals,[]);
    assert.equal(s.active,true);
});

test("a late positive PID can notify independently and repeated termination is idempotent",()=>{
    const f=fixture(),s=f.s;
    const handler=source.match(/function onProcessIdChanged\(\) \{\s*if \(([^\n]+)\)\s*request\.terminateTimedOut\(worker\.ticket\)/);
    assert.ok(handler,"production PID notify handler");
    const notify=new Function("s","with(s){if("+handler[1]+")request.terminateTimedOut(worker.ticket)}");
    s.worker.running=true;s.timedOut=true;s.worker.processId=0;
    notify(s);assert.deepEqual(f.signals,[]);
    s.worker.processId=1234;
    notify(s);notify(s);f.changed();
    assert.deepEqual(f.signals,[[1234,9]]);
    s.worker.exitDone=true;s.worker.processId=2345;
    notify(s);assert.deepEqual(f.signals,[[1234,9]]);
});
