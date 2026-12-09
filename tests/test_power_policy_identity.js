// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/PowerPolicyState.qml"),"utf8");
const logic = fs.readFileSync(path.join(__dirname,"../companion-shell/PowerPolicy.js"),"utf8").replace(/^\.pragma library\s*$/m,"");
const Logic = new Function(logic+"\nreturn {eligible,step};")();
function fixture(src, beforeAcquire = null, beforeEdge = null) {
    const scope = {Logic, qsTr:s=>s, notice:()=>{}, started:true, token:0, pendingMonitor:null,
        pendingDeviceState:null, pendingEpoch:0, pendingOwner:null, pendingTarget:"", baseline:null,
        message:"", dispatchGate:{busy:false,intent:null}, input:{enabled:true,active:true,epoch:1,control:true,battery:{present:true,plugged:true,percent:80},
        profiles:["balanced","power-saver"],profile:"balanced",busy:false}};
    const device = ()=>({busy:false,completions:[],beginMutation(){this.busy=true;return 1},
        finishMutation(lease,result){assert.equal(lease,1);this.completions.push(result);this.busy=false}});
    const d=device(), other=device(), m={requests:[],sendRadio(verb,setting,owner){this.requests.push({verb,setting,owner});return true}};
    Object.assign(scope,{monitor:m,deviceState:d,policy:scope});
    const funcs=["dispatchCurrent","invalidateDispatch","observe","observeTransition","finish","retireChangedRequest"].map(name=>{
        const start=src.indexOf("    function "+name+"(");
        return start<0?"":src.slice(start,src.indexOf("\n    }",start)+6);
    }).join("\n");
    const f=new Function("s","with(s){"+funcs+"; return {observe,finish,invalidateDispatch,retire:typeof retireChangedRequest==='function'?retireChangedRequest:()=>{}};}")(scope);
    const handler=src.match(/function onDeviceActionFinished\(owner, verb, result\) \{([\s\S]*?)\n        \}/)[1];
    scope.finish=f.finish;
    Object.defineProperty(scope,"busy",{get:()=>!!scope.token});
    const signal=new Function("s","owner","verb","result","with(s){"+handler+"}");
    const reply=(owner,target)=>signal(scope,owner,"power-profile",{ok:true,value:{powerProfile:target}});
    f.observe();
    if (beforeAcquire) d.beginMutation=function(){this.busy=true;beforeAcquire(scope,f,m);return 1;};
    if (beforeEdge) beforeEdge(scope,f,m);
    scope.input.battery.plugged=false;f.observe();
    return {scope,d,other,m,f,reply};
}
test("completion after device replacement must release only the issuing lease",()=>{
    const {scope,d,other,m,f,reply}=fixture(source);
    assert.equal(scope.token,1);
    other.beginMutation();scope.deviceState=other;f.retire();
    reply(m.requests[0].owner,"power-saver");
    assert.deepEqual(d.completions,[null]);
    assert.equal(other.busy,true);
    assert.deepEqual(other.completions,[]);
});
test("epoch retirement and stale reply cannot complete a newer request",()=>{
    const {scope,d,m,f,reply}=fixture(source);
    const owner=m.requests[0].owner;
    scope.input.epoch++;f.retire();
    assert.deepEqual(d.completions,[null]);
    f.observe();scope.input.profile="power-saver";scope.input.battery.plugged=true;f.observe();
    assert.equal(scope.token,1);
    reply(owner,"balanced");
    assert.equal(scope.token,1);
    reply(m.requests[1].owner,"balanced");
    assert.equal(scope.token,0);
    assert.equal(d.completions[1].ok,true);
});
test("same live request completes normally",()=>{
    const {scope,d,m,reply}=fixture(source);
    reply(m.requests[0].owner,"power-saver");
    assert.equal(scope.token,0);
    assert.equal(d.completions[0].ok,true);
});

test("power transition cannot dispatch a stale write after lease acquisition",()=>{
    for(const mutate of [
        (s)=>{s.input.battery.plugged=true;},
        (s)=>{s.input.profile="power-saver";},
        (s)=>{s.input.profiles=["balanced"];},
        (s)=>{s.input.epoch++;},
        (s,f)=>{s.input.battery.plugged=true;f.invalidateDispatch();s.input.battery.plugged=false;},
        (s,f,m)=>{m.actionBusy=true;},
        (s,f)=>{s.input.control=false;f.invalidateDispatch();s.input.control=true;}
    ]){
        const {scope,d,m}=fixture(source,mutate);
        assert.equal(m.requests.length,0);
        assert.deepEqual(d.completions,[null]);
        assert.equal(scope.token,0);
        assert.equal(d.busy,false);
    }
});

test("revocation during baseline or pending message publication cannot dispatch or reenter",()=>{
    for (const boundary of ["baseline","message"]){
        const {scope,d,m}=fixture(source,null,(s,f)=>{
            let value=s[boundary];
            Object.defineProperty(s,boundary,{get:()=>value,set:v=>{
                value=v;
                if(boundary==="baseline" ? v?.plugged!==false : v!=="전원 모드 변경 중…") return;
                f.observe();
                s.input.battery.plugged=true;
                f.invalidateDispatch();
                s.input.battery.plugged=false;
                f.observe();
            }});
        });
        assert.equal(m.requests.length,0,boundary);
        assert.equal(scope.token,0,boundary);
        assert.equal(d.busy,false,boundary);
        assert.deepEqual(d.completions,boundary==="baseline"?[]:[null]);
        assert.equal(scope.dispatchGate.busy,false);
    }
});
