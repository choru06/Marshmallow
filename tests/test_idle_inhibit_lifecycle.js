// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/IdleInhibitState.qml"),"utf8");
function fixture() {
    const timer=()=>({running:false,restart(){this.running=true},stop(){this.running=false}});
    const s={launchGate:{attempt:null,retiring:false},ticket:0,phase:"idle",mode:"",minutes:0,sessionAllowed:true,screenAvailable:true,
        screenDeadline:0,lastScreenTick:0,systemDeadline:0,lastSystemTick:0,message:"",executable:"daemon",
        elapsedClock:{sample:0,restart(){this.sample=0},elapsedMs(){return this.sample}},
        startup:timer(),shutdown:timer(),worker:{running:false,processId:1234,kills:[],signal(n){this.kills.push(n)}}};
    Object.defineProperties(s,{busy:{get:()=>s.phase!=="idle"||s.worker.running},
        screenRequested:{get:()=>s.mode==="screen"&&s.phase==="active"&&s.sessionAllowed&&s.screenAvailable}});
    const names=[...source.matchAll(/^    function (\w+)\(/gm)].map(x=>x[1]);
    const functions=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"};}")(s));
    return s;
}
test("revocation while publishing the command never starts a stale system lease",()=>{
    const s=fixture();
    Object.defineProperty(s.worker,"command",{set(){s.sessionAllowed=false;s.revoke();s.sessionAllowed=true;}});
    assert.equal(s.start(15),false);
    assert.equal(s.phase,"idle");assert.equal(s.worker.running,false);assert.equal(s.startup.running,false);
});
test("screen lease revoked during activation cannot be resurrected",()=>{
    const s=fixture();
    let phase="idle";
    Object.defineProperty(s,"phase",{get:()=>phase,set:v=>{phase=v;if(v==="active"){s.sessionAllowed=false;s.revoke();s.sessionAllowed=true;}}});
    assert.equal(s.startScreen(15),false);
    assert.equal(s.phase,"idle");assert.equal(s.screenRequested,false);
    assert.ok(s.message.includes("해제"));
});
test("normal system and screen leases retain their explicit state",()=>{
    const s=fixture();
    assert.equal(s.start(15),true);assert.equal(s.worker.running,true);
    s.accept(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:15}));
    assert.equal(s.phase,"active");
    assert.equal(s.stop(),true);assert.deepEqual(s.worker.kills,[15]);
    s.worker.running=false;s.finish(s.ticket);
    assert.equal(s.startScreen(30),true);assert.equal(s.screenRequested,true);
    assert.equal(s.stop(),true);assert.equal(s.phase,"idle");
});

test("revocation on mode publication leaves no stale lease fields",()=>{
    for(const method of ["start","startScreen"]){
        const s=fixture();
        let mode="";
        Object.defineProperty(s,"mode",{get:()=>mode,set:v=>{
            mode=v;
            if(v){s.sessionAllowed=false;s.revoke();s.sessionAllowed=true;}
        }});
        assert.equal(s[method](15),false);
        assert.equal(s.phase,"idle");assert.equal(s.minutes,0);
        assert.equal(s.screenDeadline,0);assert.equal(s.worker.running,false);
    }
});
test("system activation revoked synchronously preserves release status",()=>{
    const s=fixture();assert.equal(s.start(15),true);
    let phase=s.phase;
    Object.defineProperty(s,"phase",{get:()=>phase,set:v=>{
        phase=v;
        if(v==="active"){s.sessionAllowed=false;s.revoke();}
    }});
    s.accept(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:15}));
    assert.equal(s.phase,"stopping");assert.ok(s.message.includes("해제"));
    assert.deepEqual(s.worker.kills,[15]);
});
test("ticket publication cannot revive a revoked lease or admit a reentrant start",()=>{
    for (const method of ["start","startScreen"]) {
        const s=fixture();let ticket=0,reentered;
        Object.defineProperty(s,"ticket",{get:()=>ticket,set:v=>{
            ticket=v;
            if(v===1) {
                reentered=s.start(30);
                s.sessionAllowed=false;s.revoke();s.sessionAllowed=true;
            }
        }});
        assert.equal(s[method](15),false);
        assert.equal(reentered,false);
        assert.equal(s.phase,"idle");assert.equal(s.worker.running,false);
        assert.equal(s[method](30),true);
    }
});
test("late start after failed launch reacquires a bounded stopping lease",()=>{
    const s=fixture();assert.equal(s.start(15),true);
    s.worker.running=false;s.finish(s.ticket);
    s.worker.running=true;s.startedWorker();
    assert.equal(s.phase,"stopping");assert.equal(s.shutdown.running,true);
    assert.deepEqual(s.worker.kills,[15]);assert.equal(s.start(30),false);
    s.worker.running=false;s.finish(s.ticket);assert.equal(s.phase,"idle");
});

test("screen elapsed budget ignores retired or backward samples and expires exactly once",()=>{
    const s=fixture();
    for(const minutes of [15,30,60]){
        s.elapsedClock.sample=123456;
        assert.equal(s.startScreen(minutes),true);
        assert.equal(s.lastScreenTick,0);
        assert.equal(s.screenDeadline,minutes*60000);
        s.tickScreen(minutes*60000-1);
        assert.equal(s.screenRequested,true);
        const deadline=s.screenDeadline;
        for(const bad of [NaN,Infinity,-1,0,minutes*60000-2]){
            s.tickScreen(bad);
            assert.equal(s.screenDeadline,deadline);
            assert.equal(s.lastScreenTick,deadline-1);
        }
        s.tickScreen(deadline);
        assert.equal(s.screenRequested,false);
        assert.equal(s.phase,"idle");
        s.tickScreen(deadline+1);
        assert.equal(s.phase,"idle");
    }
});
test("system elapsed readout cannot synthesize a helper release",()=>{
    const s=fixture();assert.equal(s.start(15),true);
    s.elapsedClock.sample=987654;
    s.accept(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:15}));
    assert.equal(s.lastSystemTick,0);assert.equal(s.systemDeadline,900000);
    s.tickSystem(900001);
    assert.equal(s.phase,"active");assert.equal(s.worker.running,true);
    s.tickSystem(5);assert.equal(s.lastSystemTick,900001);
    s.accept(JSON.stringify({version:1,kind:"idle-inhibit",state:"expired"}));
    assert.equal(s.phase,"stopping");
});

test("pre-PID cancellation never sends a process-group signal",()=>{
    for(const pid of [null,0,-1,undefined,NaN,Infinity,1.5,"1234"]) {
        const s=fixture();
        s.worker.processId=pid;
        assert.equal(s.start(15),true);
        assert.equal(s.stop(),true);
        assert.deepEqual(s.worker.kills,[]);
        assert.equal(s.phase,"stopping");
        s.finish(s.ticket);
        assert.equal(s.phase,"idle");
        assert.equal(s.start(30),true);
    }
});
test("late PID allocation after revocation still terminates only the child",()=>{
    const s=fixture();
    let running=false, terminateRequests=0;
    Object.defineProperty(s.worker,"running",{
        get:()=>running,set:value=>{if(value)running=true;else terminateRequests++;}
    });
    s.worker.processId=0;
    assert.equal(s.start(15),true);
    s.sessionAllowed=false;
    s.revoke();
    assert.equal(s.phase,"stopping");
    assert.deepEqual(s.worker.kills,[]);
    assert.equal(terminateRequests,1);
    s.worker.processId=4312;
    s.startedWorker();
    assert.deepEqual(s.worker.kills,[15]);
    assert.equal(s.shutdown.running,true);
    assert.equal(s.start(30),false);
    running=false;
    s.finish(s.ticket);
    assert.equal(s.phase,"idle");
});
test("startup and shutdown timeout use the same PID-safe termination path",()=>{
    const s=fixture();
    const startup=source.match(/id: startup[\s\S]*?onTriggered: \{([\s\S]*?)\n        \}/)[1];
    const shutdown=source.match(/id: shutdown[\s\S]*?onTriggered:([^\n]*)/)[1];
    const invoke=body=>new Function("s","with(s){"+body+"}")(Object.assign(s,{lease:s}));
    assert.equal(s.start(15),true);
    s.worker.processId=0;
    invoke(startup);
    assert.deepEqual(s.worker.kills,[]);
    assert.equal(s.phase,"stopping");
    // Model a QProcess that is still starting despite the termination request.
    s.worker.running=true;
    invoke(shutdown);
    assert.deepEqual(s.worker.kills,[]);
    s.worker.running=true;
    s.worker.processId=4312;
    s.startedWorker();
    invoke(shutdown);
    assert.deepEqual(s.worker.kills,[15,9]);
});

test("an old screen tick cannot expire a replacement lease",()=>{
    const s=fixture();assert.equal(s.startScreen(60),true);
    let tick=0,replaced=false;
    Object.defineProperty(s,"lastScreenTick",{get:()=>tick,set:v=>{
        tick=v;
        if(v===3600000 && !replaced){
            replaced=true;
            assert.equal(s.stop(),true);
            assert.equal(s.startScreen(15),true);
        }
    }});
    s.tickScreen(3600000);
    assert.equal(replaced,true);
    assert.equal(s.screenRequested,true);
    assert.equal(s.minutes,15);
    assert.equal(s.lastScreenTick,0);
    assert.equal(s.screenDeadline,900000);
});
test("system exit retains ownership until all retiring fields are cleared",()=>{
    const s=fixture();assert.equal(s.start(15),true);
    s.worker.running=false;
    let message=s.message,attempted=false,nested;
    Object.defineProperty(s,"message",{get:()=>message,set:v=>{
        message=v;
        if(!attempted && v.includes("연결이 종료")){
            attempted=true;
            s.stop();
            nested=s.start(30);
        }
    }});
    s.finish(s.ticket);
    assert.equal(attempted,true);
    assert.equal(nested,false);
    assert.equal(s.worker.running,false);
    assert.equal(s.phase,"idle");
    assert.equal(s.minutes,0);
    assert.equal(s.start(30),true);
});
test("retirement cannot recursively clear a newer request",()=>{
    const s=fixture();assert.equal(s.start(15),true);
    s.worker.running=false;
    let mode=s.mode,attempted=false,nested;
    Object.defineProperty(s,"mode",{get:()=>mode,set:v=>{
        mode=v;
        if(!attempted && v===""){
            attempted=true;
            s.finish(s.ticket);
            nested=s.start(30);
        }
    }});
    s.finish(s.ticket);
    assert.equal(attempted,true);
    assert.equal(nested,false);
    assert.equal(s.phase,"idle");
    assert.equal(s.worker.running,false);
});

test("startup timeout cannot cancel a replacement from its message observer",()=>{
    const s=fixture();assert.equal(s.start(15),true);
    s.worker.running=false;
    let message=s.message,attempted=false,nested;
    Object.defineProperty(s,"message",{get:()=>message,set:v=>{
        message=v;
        if(!attempted && v.includes("응답이 없습니다")){
            attempted=true;
            s.stop();
            nested=s.start(30);
        }
    }});
    const startup=source.match(/id: startup[\s\S]*?onTriggered: \{([\s\S]*?)\n        \}/)[1];
    new Function("s","with(s){"+startup+"}")(Object.assign(s,{lease:s}));
    assert.equal(attempted,true);
    assert.equal(nested,false);
    assert.equal(s.phase,"idle");
    assert.ok(s.message.includes("응답이 없습니다"));
    assert.deepEqual(s.worker.kills,[]);
    assert.equal(s.shutdown.running,false);
    assert.equal(s.start(30),true);
});

for(const boundary of ["stop","terminal","late-start"]){
    test(boundary+" owns shutdown publication until the old worker is retired",()=>{
        const s=fixture();assert.equal(s.start(15),true);
        s.worker.running=false;
        if(boundary==="late-start"){
            s.finish(s.ticket);
            s.worker.running=true;
        }
        let phase=s.phase,attempted=false,nested;
        Object.defineProperty(s,"phase",{get:()=>phase,set:v=>{
            phase=v;
            if(v==="stopping" && !attempted){
                attempted=true;
                s.worker.running=false;
                s.finish(s.ticket);
                nested=s.start(30);
            }
        }});
        if(boundary==="stop") assert.equal(s.stop(),true);
        else if(boundary==="terminal") s.accept(JSON.stringify({version:1,kind:"idle-inhibit",state:"expired"}));
        else s.startedWorker();
        assert.equal(attempted,true);
        assert.equal(nested,false);
        assert.equal(s.phase,"idle");
        assert.equal(s.minutes,0);
        assert.deepEqual(s.worker.kills,[]);
        assert.equal(s.shutdown.running,false);
        assert.equal(s.startup.running,false);
        assert.equal(s.start(30),true);
    });
}

test("late started reassertion cannot signal the next worker",()=>{
    const s=fixture();assert.equal(s.start(15),true);
    assert.equal(s.stop(),true);
    s.shutdown.stop();
    let armed=false,attempted=false,nested;
    Object.defineProperty(s.shutdown,"running",{get:()=>armed,set:v=>{
        armed=v;
        if(v && !attempted){
            attempted=true;
            s.worker.running=false;
            s.finish(s.ticket);
            nested=s.start(30);
        }
    }});
    s.startedWorker();
    assert.equal(attempted,true);
    assert.equal(nested,false);
    assert.deepEqual(s.worker.kills,[15]);
    assert.equal(s.phase,"idle");
    assert.equal(s.shutdown.running,false);
    assert.equal(s.start(30),true);
});

test("active acknowledgement cannot reset a replacement screen clock",()=>{
    const s=fixture();assert.equal(s.start(15),true);
    let running=s.startup.running,replaced=false;
    Object.defineProperty(s.startup,"running",{get:()=>running,set:v=>{
        running=v;
        if(!v && !replaced){
            replaced=true;
            s.worker.running=false;
            assert.equal(s.stop(),true);
            assert.equal(s.startScreen(30),true);
            s.elapsedClock.sample=120000;
            s.tickScreen(120000);
        }
    }});
    s.accept(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:15}));
    assert.equal(replaced,true);
    assert.equal(s.phase,"active");
    assert.equal(s.mode,"screen");
    assert.equal(s.elapsedClock.sample,120000);
    assert.equal(s.lastScreenTick,120000);
});

test("terminal reply keeps a running worker bounded without signalling early",()=>{
    for(const state of ["expired","unavailable","cancelled"]){
        const s=fixture();assert.equal(s.start(15),true);
        s.accept(JSON.stringify({version:1,kind:"idle-inhibit",state}));
        assert.equal(s.phase,"stopping");
        assert.equal(s.startup.running,false);
        assert.equal(s.shutdown.running,true);
        assert.deepEqual(s.worker.kills,[]);
        const notice=s.message;
        s.worker.running=false;
        s.finish(s.ticket);
        assert.equal(s.phase,"idle");
        assert.equal(s.message,notice);
        assert.equal(s.shutdown.running,false);
    }
});
