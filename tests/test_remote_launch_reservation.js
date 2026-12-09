// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/RemoteState.qml"),"utf8");
function fixture(){
    const s={available:true,phase:"idle",errorMessage:"",statusText:"",activeServer:"",activeMonitor:"",activeDpi:0,
        activeCodec:"",activeBrightness:-1,helper:"/remote.py",sessionLaunchGate:{attempt:null},
        sessionProcess:{running:false,environment:{},command:[],signals:0,signal(){this.signals++;}},
        sessionDrain:{stop(){}},sessionLaunchCheck:{running:false,stop(){this.running=false;},restart(){this.running=true;}},
        hides:0,hideRequested(){s.hides++;}};
    Object.defineProperty(s,"active",{get:()=>s.phase!=="idle"});
    const names=["connect","disconnect"];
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
