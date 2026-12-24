// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/RemoteState.qml"),"utf8");
function fixture(){
    const s={available:true,phase:"idle",errorMessage:"",statusText:"",activeServer:"",activeMonitor:"",activeDpi:0,
        activeCodec:"",activeBrightness:-1,helper:"/remote.py",sessionLaunchGate:{attempt:null,finishing:false},
        emptySessionEnvironment:{environment:{}},
        sessionEnvironmentCarrier:{createObject:(_,props)=>({environment:props.environment,destroy(){}})},
        sessionProcess:{running:false,ticket:0,processId:1234,environment:{},command:[],signals:0,signal(){this.signals++;}},
        sessionDrain:{stop(){}},sessionLaunchCheck:{running:false,stop(){this.running=false;},restart(){this.running=true;}},
        hides:0,hideRequested(){s.hides++;}};
    s.remote=s;
    Object.defineProperty(s,"active",{get:()=>s.phase!=="idle"});
    const names=["setSessionEnvironment","clearSessionEnvironment","connect","disconnect","sessionCurrent","signalSession","sessionStarted"].filter(n=>source.includes("    function "+n+"("));
    const functions=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6);}).join("\n");
    Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"};}")(s));
    return s;
}
function onWrite(obj,key,callback){
    let value=obj[key],done=false;
    Object.defineProperty(obj,key,{get:()=>value,set:next=>{value=next;if(!done){done=true;callback(next);}}});
}
const profile={server:"original",codec:"rfx",fullscreen:true};
test("cancel during phase or environment publication never starts a helper",()=>{
    for(const field of ["phase","environment"]){
        const s=fixture();let starts=0;
        onWrite(field==="phase"?s:s.sessionProcess,field,()=>s.disconnect());
        onWrite(s.sessionProcess,"running",v=>{if(v)starts++;});
        assert.equal(s.connect(profile,"secret",true),false);
        assert.equal(starts,0);assert.equal(s.phase,"idle");
        assert.deepEqual(s.sessionProcess.environment,{});assert.equal(s.hides,0);
        assert.equal(s.sessionLaunchCheck.running,false);
    }
});
test("payload getter cannot reenter or substitute the visible identity",()=>{
    const s=fixture();let nested,reads=0;
    const p={get server(){reads++;nested=s.connect(profile,"nested",false);return reads===1?"observed":"changed";},codec:"rfx",fullscreen:false};
    assert.equal(s.connect(p,"secret",false),true);
    assert.equal(nested,false);assert.equal(reads,1);
    assert.equal(s.activeServer,"observed");
    assert.equal(JSON.parse(s.sessionProcess.environment.MARSHMALLOW_RDP_PAYLOAD).profile.server,"observed");
});
test("invalid payload releases reservation without leaving a secret",()=>{
    const s=fixture(),p={};p.self=p;
    let result;try{result=s.connect(p,"secret",false);}catch(_){result="threw";}
    assert.equal(result,false);assert.equal(s.phase,"idle");
    assert.deepEqual(s.sessionProcess.environment,{});
    assert.equal(s.connect(profile,"valid",false),true);
});
test("normal dispatch retains payload, starts timer and hides fullscreen panel",()=>{
    const s=fixture();assert.equal(s.connect(profile,"secret",true),true);
    assert.equal(s.phase,"connecting");assert.equal(s.sessionProcess.running,true);
    assert.equal(s.sessionLaunchCheck.running,true);assert.equal(s.hides,1);
    assert.equal(s.disconnect(),true);assert.equal(s.sessionProcess.signals,1);
});

test("immediate client-running still hides fullscreen but immediate cancellation does not",()=>{
    for(const next of ["client-running","disconnecting","idle"]){
        const s=fixture();onWrite(s.sessionProcess,"running",v=>{if(v)s.phase=next;});
        assert.equal(s.connect(profile,"secret",true),true);
        assert.equal(s.hides,next==="client-running"?1:0);
    }
});

test("cancel before PID allocation never signals a process group",()=>{
    for(const pid of [0,-1,null,undefined,NaN,Infinity,1.5,"1234",2147483648,4294967296]){
        const s=fixture();assert.equal(s.connect(profile,"secret",false),true);
        s.sessionProcess.processId=pid;
        assert.equal(s.disconnect(),true);
        assert.equal(s.sessionProcess.signals,0);
        s.sessionProcess.running=true;s.sessionProcess.processId=1234;
        if(s.sessionStarted)s.sessionStarted();
        assert.equal(s.sessionProcess.signals,1);
        assert.deepEqual(s.sessionProcess.environment,{});
    }
});
test("late start of a retired session clears credentials and terminates only its child",()=>{
    const s=fixture();assert.equal(s.connect(profile,"secret",false),true);
    s.phase="idle";s.sessionProcess.finishedReported=true;
    if(s.sessionStarted)s.sessionStarted();
    assert.equal(s.sessionProcess.signals,1);
    assert.deepEqual(s.sessionProcess.environment,{});
});

test("a failed session environment conversion cannot dispatch or block a clean retry",()=>{
    for(const fail of [()=>null,()=>{throw Error("fixture");}]){
        const s=fixture(),create=s.sessionEnvironmentCarrier.createObject;
        let nested;
        s.sessionEnvironmentCarrier.createObject=()=>{
            nested=s.connect(profile,"nested",false);
            return fail();
        };
        assert.equal(s.connect(profile,"fixture",false),false);
        assert.equal(nested,false);
        assert.equal(s.phase,"idle");
        assert.equal(s.sessionLaunchGate.attempt,null);
        assert.equal(s.sessionProcess.running,false);
        assert.equal(s.sessionLaunchCheck.running,false);
        assert.deepEqual(s.sessionProcess.environment,{});
        assert.equal(s.hides,0);
        s.sessionEnvironmentCarrier.createObject=create;
        assert.equal(s.connect(profile,"next",false),true);
        assert.equal(JSON.parse(s.sessionProcess.environment.MARSHMALLOW_RDP_PAYLOAD).password,"next");
    }
});
test("a rejected environment write disposes its carrier and clears before releasing the launch",()=>{
    const s=fixture();
    let disposed=0,current={},nested;
    s.sessionEnvironmentCarrier.createObject=(_,props)=>({environment:props.environment,destroy(){disposed++;}});
    Object.defineProperty(s.sessionProcess,"environment",{get:()=>current,set:value=>{
        current=value;
        if (value.MARSHMALLOW_RDP_PAYLOAD) {
            nested=s.connect(profile,"nested",false);
            throw Error("fixture");
        }
    }});
    assert.equal(s.connect(profile,"fixture",false),false);
    assert.equal(nested,false);
    assert.equal(disposed,1);
    assert.equal(s.sessionProcess.running,false);
    assert.equal(s.sessionLaunchGate.attempt,null);
    assert.equal(s.phase,"idle");
    assert.deepEqual(current,{});
});
test("started clears the session environment independently of the launch carrier",()=>{
    const s=fixture();
    let disposed=0;
    s.sessionEnvironmentCarrier.createObject=(_,props)=>({environment:props.environment,destroy(){disposed++;}});
    assert.equal(s.connect(profile,"fixture",false),true);
    assert.equal(disposed,1);
    s.sessionEnvironmentCarrier.createObject=()=>null;
    s.sessionStarted();
    assert.deepEqual(s.sessionProcess.environment,{});
    assert.equal(s.phase,"connecting");
});
