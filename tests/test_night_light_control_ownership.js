// SPDX-License-Identifier: MIT
const fs=require("node:fs"),path=require("node:path"),test=require("node:test"),assert=require("node:assert/strict");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/NightLightState.qml"),"utf8");
function fixture(){
    const calls=[],later=[];
    const s={controlGate:{launching:false,finishing:false},destroying:false,settings:{enabled:true},desired:4000,
        supported:true,backend:"hyprsunset",liveAdjust:true,programs:{hyprctl:"hyprctl"},applied:0,
        external:false,attachTried:false,gaveUp:false,failures:0,message:"",phase:"off",helperStopping:false,helperReady:false,
        helper:{running:false},retryTimer:{running:false,stop(){}},
        control:{running:false,purpose:"",kelvin:0,exitCode:-1,command:[]},
        controlDeadline:{restart(){},stop(){}},
        Logic:{hyprctlCommand:(_program,k)=>["hyprctl",k]},
        Qt:{callLater(fn){later.push(fn);}},
        startHelper(k){calls.push(["helper",k]);this.helper.running=true;},
        stopHelper(){calls.push(["stop"]);this.helperStopping=true;}};
    let running=false;
    Object.defineProperty(s.control,"running",{get:()=>running,set:v=>{running=v;if(v)calls.push(["control",s.control.kelvin]);}});
    const names=["controlPending","reconcile","runControl","finishControl"].filter(n=>source.includes("    function "+n+"("));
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
