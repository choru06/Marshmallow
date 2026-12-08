// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/PowerPolicyState.qml"),"utf8");
const logic = fs.readFileSync(path.join(__dirname,"../companion-shell/PowerPolicy.js"),"utf8").replace(/^\.pragma library\s*$/m,"");
const Logic = new Function(logic+"\nreturn {eligible,step};")();
function fixture(src) {
    const later = [];
    const scope = {Logic, Qt:{callLater:fn=>later.push(fn)}, qsTr:s=>s, notice:()=>{}, started:true, token:0, pendingMonitor:null,
        pendingDeviceState:null, pendingEpoch:0, pendingOwner:null, pendingRetired:false, pendingTarget:"", baseline:null,
        message:"", input:{enabled:true,active:true,epoch:1,control:true,battery:{present:true,plugged:true,percent:80},
        profiles:["balanced","power-saver"],profile:"balanced",busy:false}};
    const device = ()=>({busy:false,completions:[],beginMutation(){this.busy=true;return 1},
        finishMutation(lease,result){assert.equal(lease,1);this.completions.push(result);this.busy=false}});
    const d=device(), other=device(), m={requests:[],sendRadio(verb,setting,owner){this.requests.push({verb,setting,owner});return true}};
    Object.assign(scope,{monitor:m,deviceState:d,policy:scope});
    const funcs=["observe","finish","retireChangedRequest"].map(name=>{
        const start=src.indexOf("    function "+name+"(");
        return start<0?"":src.slice(start,src.indexOf("\n    }",start)+6);
    }).join("\n");
    const f=new Function("s","with(s){"+funcs+"; return {observe,finish,retire:typeof retireChangedRequest==='function'?retireChangedRequest:()=>{}};}")(scope);
    const handler=src.match(/function onDeviceActionFinished\(owner, verb, result\) \{([\s\S]*?)\n        \}/)[1];
    scope.finish=f.finish;
    Object.defineProperty(scope,"busy",{get:()=>!!scope.token});
    const signal=new Function("s","owner","verb","result","with(s){"+handler+"}");
    const reply=(owner,target)=>signal(scope,owner,"power-profile",{ok:true,value:{powerProfile:target}});
    f.observe();scope.input.battery.plugged=false;f.observe();
    return {scope,d,other,m,f,reply,drain(){while(later.length)later.shift()();}};
}
test("completion after device replacement must release only the issuing lease",()=>{
    const {scope,d,other,m,f,reply,drain}=fixture(source);
    assert.equal(scope.token,1);
    other.beginMutation();scope.deviceState=other;f.retire();
    reply(m.requests[0].owner,"power-saver");
    assert.equal(scope.token,1);
    drain();
    assert.deepEqual(d.completions,[null]);
    assert.equal(other.busy,true);
    assert.deepEqual(other.completions,[]);
});
test("epoch retirement and stale reply cannot complete a newer request",()=>{
    const {scope,d,m,f,reply,drain}=fixture(source);
    const owner=m.requests[0].owner;
    scope.input.epoch++;f.retire();
    assert.equal(scope.token,1);
    drain();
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

test("transient epoch change invalidates before deferred lease release",()=>{
    const {scope,d,m,f,reply,drain}=fixture(source);
    scope.input.epoch++;f.retire();
    assert.equal(scope.token,1);
    scope.input.epoch--;f.retire();
    reply(m.requests[0].owner,"power-saver");
    assert.deepEqual(d.completions,[]);
    drain();
    assert.deepEqual(d.completions,[null]);
    assert.equal(scope.token,0);
});
