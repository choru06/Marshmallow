// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/BridgeProcess.qml"),"utf8");
const logic=fs.readFileSync(path.join(__dirname,"../companion-shell/BridgeRequestLogic.js"),"utf8").replace(/^\.pragma library\s*$/m,"");
const Logic=new Function(logic+"\nreturn {copyLaunch};")();
function fixture(){
    const timer=()=>({running:false,restart(){this.running=true},stop(){this.running=false}});
    const results=[],later=[];
    const s={Logic,active:false,timedOut:false,serial:0,completionGate:{busy:false,launching:false},
        worker:{running:false,ticket:0,resultCode:-1,resultStatus:0,reply:"",exitDone:false,outputDone:false},
        launchCheck:timer(),deadline:timer(),drain:timer(),Qt:{callLater:f=>later.push(f)},finished:r=>results.push(r)};
    s.request=s;
    Object.defineProperty(s,"running",{get:()=>s.active||s.worker.running});
    const names=["startWithEnvironment","complete","finishWhenReady","checkLaunch"];
    const available=names.filter(n=>source.includes("    function "+n+"("));
    const fns=available.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    Object.assign(s,new Function("s","with(s){"+fns+";return {"+available.join(",")+"}}")(s));
    const exit=()=>{s.worker.resultCode=0;s.worker.resultStatus=0;s.worker.exitDone=true;s.launchCheck.stop();s.deadline.stop();s.drain.restart();};
    return {s,results,exit,drain:()=>{while(later.length)later.shift()()}};
}
test("synchronous exit does not rearm startup or execution watchdogs",()=>{
    const {s,exit}=fixture();let running=false;
    Object.defineProperty(s.worker,"running",{get:()=>running,set:v=>{running=v;if(v){running=false;exit()}}});
    assert.equal(s.startWithEnvironment(["helper"],{}),true);
    assert.equal(s.launchCheck.running,false);assert.equal(s.deadline.running,false);
    assert.equal(s.drain.running,true);
});
test("queued startup watchdog cannot retire a process whose exit was observed",()=>{
    const {s,exit,results,drain}=fixture();s.startWithEnvironment(["helper"],{});
    s.worker.running=false;exit();
    if(s.checkLaunch)s.checkLaunch();else s.complete(s.worker.ticket,-1,0);
    assert.deepEqual(results,[]);
    s.worker.reply='{"ok":true}';s.finishWhenReady();drain();
    assert.deepEqual(results,[{ok:true}]);
});
test("active release cannot interleave another launch before the old result",()=>{
    const {s,exit,results}=fixture();s.startWithEnvironment(["first"],{});
    let active=s.active,premature;
    Object.defineProperty(s,"active",{get:()=>active,set:v=>{active=v;if(!v)premature=s.startWithEnvironment(["premature"],{})}});
    s.worker.running=false;exit();s.worker.reply='{"ok":true}';
    s.complete(s.worker.ticket,0,0);
    assert.equal(premature,false);assert.deepEqual(results,[{ok:true}]);
    assert.equal(s.startWithEnvironment(["next"],{}),true);
    assert.deepEqual(s.worker.command,["next"]);
});

test("caller-owned accessors cannot replace a request while its launch is copied",()=>{
    const {s}=fixture();let reentered;
    const command=["helper"];
    Object.defineProperty(command,0,{get(){reentered=s.startWithEnvironment(["other"],{});return "helper"}});
    assert.equal(s.startWithEnvironment(command,{}),true);
    assert.equal(reentered,false);assert.equal(s.serial,1);
    assert.deepEqual(s.worker.command,["helper"]);
});
test("throwing launch accessor releases the reservation",()=>{
    const {s}=fixture();
    const env={get PAYLOAD(){throw Error("fixture")}};
    assert.equal(s.startWithEnvironment(["helper"],env),false);
    assert.equal(s.active,false);
    assert.equal(s.startWithEnvironment(["next"],{}),true);
});
