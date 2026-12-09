// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/LockScreenController.qml"),"utf8");
const logic=fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/StandaloneLogic.js"),"utf8");
const Logic=new Function(logic.replace(/^\.pragma library\s*$/m,"")+"\nreturn {lockAuthOutcome,lockRetryDelayMs,lockPamErrorMessage};")();
function fixture(){
    const owner={locked:true,secure:true},timer={stop(){},restart(){}};
    const s={sessionLock:owner,pam:{active:false,abort(){}},Logic,attemptOpen:true,authenticating:true,
        responder:null,secondaryPrompt:false,message:"checking",messageIsError:false,failures:0,waiting:false,
        retryTicksRemaining:0,retryIntervalMs:250,attempt:0,unlockRequested:false,deadline:timer,retryTick:timer,
        lockEpoch:{value:0},unlockGate:{busy:false}};
    Object.defineProperty(s,"locked",{get:()=>s.sessionLock.locked});
    const names=[...source.matchAll(/^    function (\w+)\(/gm)].map(m=>m[1]);
    const bodies=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)});
    Object.assign(s,new Function("s","with(s){"+bodies.join("\n")+";return {"+names.join(",")+"}}")(s));
    function relock(){owner.locked=false;s.lockEpoch.value++;owner.locked=true;s.lockEpoch.value++;}
    return {s,owner,relock};
}
function during(obj,key,condition,callback){
    let v=obj[key],done=false;
    Object.defineProperty(obj,key,{get:()=>v,set(next){const previous=v;v=next;if(!done&&previous!==next&&condition(next)){done=true;callback();}}});
}
test("PAM success cannot unlock a new lock generation during attempt retirement",()=>{
    const {s,owner,relock}=fixture();
    during(s,"attemptOpen",v=>!v,relock);
    s.pamCompleted("success");
    assert.equal(owner.locked,true);
    assert.equal(s.attemptOpen,false);
});
test("logind authorization cannot follow a replaced lock object during closeAttempt",()=>{
    const {s,owner}=fixture(),replacement={locked:true,secure:true};
    during(s,"attemptOpen",v=>!v,()=>{s.sessionLock=replacement;s.lockEpoch.value++;});
    assert.equal(s.sessionUnlockRequested(),false);
    assert.equal(replacement.locked,true);
    assert.equal(owner.locked,true);
});
test("unlockRequested publication can retire consent before the final write",()=>{
    const {s,owner,relock}=fixture();
    during(s,"unlockRequested",v=>v,relock);
    s.pamCompleted("success");
    assert.equal(owner.locked,true);
    assert.equal(s.unlockRequested,false);
});
test("UI cleanup cannot unlock a generation that changed while clearing retry state",()=>{
    const {s,owner,relock}=fixture();
    s.retryTicksRemaining=4;
    during(s,"retryTicksRemaining",v=>v===0,relock);
    s.pamCompleted("success");
    assert.equal(owner.locked,true);
});
test("normal PAM and logind unlocks still target the same live lock",()=>{
    for(const mode of ["pam","logind"]){
        const {s,owner}=fixture();
        if(mode==="pam")s.pamCompleted("success");
        else assert.equal(s.sessionUnlockRequested(),true);
        assert.equal(owner.locked,false);
    }
});
test("failure cannot unlock and duplicate success after completion has no authority",()=>{
    const {s,owner}=fixture();s.pamCompleted("failed");assert.equal(owner.locked,true);
    s.pamCompleted("success");assert.equal(owner.locked,true);assert.equal(s.attemptOpen,false);
});
