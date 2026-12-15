// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/RemoteState.qml"),"utf8");
function fixture(){
    const notices=[];
    const s={phase:"connecting",statusText:"connecting",errorMessage:"",activeBrightness:-1,
        emptySessionEnvironment:{environment:{}},sessionLaunchGate:{attempt:null,finishing:false},sessionProcess:{running:true,ticket:1,processId:1234,signals:0,signal(){this.signals++;},finishedReported:false,exitObserved:false,terminal:null,exitCode:-1,exitStatus:-1,environment:{}},
        sessionLaunchCheck:{stop(){},restart(){}},sessionDrain:{running:false,stop(){this.running=false},restart(){this.running=true}},notified:m=>notices.push(m),refresh(){}};
    Object.defineProperty(s,"active",{get:()=>s.phase!=="idle"});
    const names=["clearSessionEnvironment","finishSession","observeSessionStopped","finishObservedSession","handleSessionLine","sessionCurrent","signalSession","disconnect"].filter(n=>source.includes("    function "+n+"("));
    const functions=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"};}")(s));
    const terminal=(ok,message)=>s.handleSessionLine(JSON.stringify({event:"finished",ok,message}));
    const exit=(code,status)=>{s.sessionProcess.running=false;s.sessionProcess.exitObserved=true;s.sessionProcess.exitCode=code;s.sessionProcess.exitStatus=status;if(s.finishObservedSession)s.finishObservedSession();};
    return {s,notices,terminal,exit};
}
test("terminal success cannot publish before exit or hide failed exit",()=>{
    for(const [code,status] of [[1,0],[0,1],[9,1]]){
        const {s,notices,terminal,exit}=fixture();
        terminal(true,"fixture-success");
        assert.equal(s.phase,"disconnecting");assert.deepEqual(notices,[]);
        terminal(false,"duplicate");
        exit(code,status);
        assert.equal(s.phase,"idle");assert.equal(notices.length,1);
        assert.notEqual(notices[0],"fixture-success");assert.ok(s.errorMessage);
    }
});
test("normal success and specific normal failure survive both delivery orders",()=>{
    for(const ok of [true,false])for(const exitFirst of [true,false]){
        const {s,notices,terminal,exit}=fixture();
        if(exitFirst)exit(ok?0:1,0);
        terminal(ok,"fixture-result");
        if(!exitFirst)exit(ok?0:1,0);
        assert.equal(s.phase,"idle");assert.deepEqual(notices,["fixture-result"]);
        assert.equal(ok?s.statusText:s.errorMessage,"fixture-result");
    }
});

test("running false after an expired drain establishes a fresh bounded drain",()=>{
    const {s}=fixture();
    s.sessionProcess.exitObserved=true;
    s.sessionProcess.exitCode=0;s.sessionProcess.exitStatus=0;
    s.sessionProcess.running=false;
    if(s.observeSessionStopped)s.observeSessionStopped();else s.finishObservedSession();
    assert.equal(s.sessionDrain.running,true);
    assert.equal(s.phase,"connecting");
});

test("cancel during a progress property notification cannot be overwritten",()=>{
    for(const field of ["phase","activeServer","activeMonitor","activeDpi","activeCodec","activeBrightness"]){
        const {s}=fixture();let value=s[field],armed=true;
        Object.defineProperty(s,field,{get:()=>value,set:v=>{
            value=v;if(armed){armed=false;s.disconnect();}
        }});
        s.handleSessionLine(JSON.stringify({event:"client-running",server:"host",monitor:"monitor",dpi:125,codec:"rfx",brightnessApplied:60}));
        assert.equal(s.phase,"disconnecting",field);
        assert.ok(s.statusText.includes("종료"),field);
        assert.equal(s.sessionProcess.signals,1,field);
    }
});
test("terminal line before dispatch is ignored, even during launch publication",()=>{
    const {s,terminal,notices}=fixture();
    s.sessionLaunchGate.attempt={dispatched:false};
    terminal(true,"stale");assert.equal(s.sessionProcess.terminal,null);
    assert.equal(s.phase,"connecting");assert.deepEqual(notices,[]);
});

test("a helper that never started clears the payload before publishing its result",()=>{
    const {s,notices}=fixture();
    s.sessionProcess.environment={MARSHMALLOW_RDP_PAYLOAD:"fixture"};
    s.sessionProcess.running=false;
    s.notified=m=>{
        assert.deepEqual(s.sessionProcess.environment,{});
        notices.push(m);
    };
    s.finishSession(false,"fixture failure",true);
    assert.deepEqual(notices,["fixture failure"]);
    assert.equal(s.sessionLaunchGate.finishing,false);
    assert.equal(s.phase,"idle");
});
test("a failed reset cannot suppress retirement or the failure notice",()=>{
    const {s,notices}=fixture();
    s.sessionProcess.running=false;
    Object.defineProperty(s.sessionProcess,"environment",{set(){throw Error("fixture");}});
    s.finishSession(false,"fixture failure",true);
    assert.deepEqual(notices,["fixture failure"]);
    assert.equal(s.sessionLaunchGate.finishing,false);
    assert.equal(s.phase,"idle");
});
