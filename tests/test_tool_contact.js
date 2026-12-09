// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const root=path.join(__dirname,"../companion-shell");
const qml=fs.readFileSync(path.join(root,"ToolPage.qml"),"utf8");
const lock=fs.readFileSync(path.join(root,"ScrollContactLock.qml"),"utf8");
const source=fs.readFileSync(path.join(root,"ScrollContactLogic.js"),"utf8").replace(/^\.pragma library\s*$/m,"");
const Logic=new Function(source+"\nreturn {fresh,acquire,begin,release,clear};")();
function fixture(){
    const s={state:Logic.fresh(),presentationActive:true,dragging:false,revealPending:false,
        followFocus:true,alignTallOnReveal:true,requests:0,cancels:0,Logic,
        delay:{running:false,restart(){this.running=true},stop(){this.running=false}},
        revealAfterLayout(){s.requests++},lockStarted(){s.cancels++}};
    Object.defineProperty(s,"interactionLocks",{get(){return s.state.leases.length}});
    Object.defineProperty(s,"interactionLocked",{get(){return s.interactionLocks>0}});
    Object.defineProperty(s,"locked",{get(){return s.state.locked}});
    const ctx=vm.createContext(s);
    for(const name of ["acquire","beginHold","release","reset"]){
        const m=lock.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,name);vm.runInContext(m[0],ctx);
    }
    const suspend=qml.match(/    function suspendFollowingFocus\(\) \{[^]*?\n    }/)[0];
    vm.runInContext(suspend,ctx);
    const handler=qml.match(/    onInteractionLockedChanged: \{([^]*?)\n    \}/)[1];
    s.releaseLease=token=>{const prior=s.interactionLocked;s.release(token);
        if(prior!==s.interactionLocked)vm.runInContext("(function(){"+handler+"})()",ctx);};
    return s;
}
test("held input defers reveal until the final holder releases",()=>{
    const s=fixture(),a=s.acquire(false);
    assert.equal(s.locked,false);assert.equal(s.delay.running,true);
    s.revealPending=true;s.beginHold();const b=s.acquire(true);s.releaseLease(a);s.releaseLease(a);
    assert.equal(s.locked,true);assert.equal(s.requests,0);
    s.releaseLease(b);assert.equal(s.locked,false);assert.equal(s.requests,1);
    assert.equal(s.interactionLocks,0);
});
test("immediate slider hold and stale timer are bounded",()=>{
    const s=fixture();s.releaseLease(0);s.beginHold();
    assert.equal(s.interactionLocks,0);assert.equal(s.locked,false);
    const a=s.acquire(true);assert.equal(s.locked,true);assert.equal(s.cancels,1);
    s.releaseLease(a);assert.equal(s.locked,false);
    s.beginHold();assert.equal(s.cancels,1);
});
test("a genuine scroll clears pending reveal",()=>{
    const s=fixture(),a=s.acquire(false);s.dragging=true;
    // Qt onDraggingChanged stops the owned timer.
    s.delay.stop();s.revealPending=true;s.suspendFollowingFocus();s.releaseLease(a);
    assert.equal(s.delay.running,false);assert.equal(s.followFocus,false);
    assert.equal(s.revealPending,false);assert.equal(s.requests,0);
});
test("presentation reset invalidates previous lease without affecting the next",()=>{
    const s=fixture(),old=s.acquire(true);
    s.presentationActive=false;s.reset();
    assert.equal(s.locked,false);assert.equal(s.acquire(true),0);
    s.presentationActive=true;const fresh=s.acquire(true);
    assert.notEqual(old,fresh);
    s.releaseLease(old);assert.equal(s.locked,true);assert.equal(s.interactionLocks,1);
    s.releaseLease(fresh);assert.equal(s.locked,false);assert.equal(s.interactionLocks,0);
});
test("lease state is atomic across 65,536 seeded transitions",()=>{
    let seed=0x3456789a;
    const rand=n=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return (seed>>>8)%n;};
    let count=0;
    for(let run=0;run<128;run++){
        let state=Logic.fresh(),held=new Set(),retired=[],locked=false,last=0;
        for(let i=0;i<512;i++){
            switch(rand(5)){
            case 0:{const r=Logic.acquire(state);assert.ok(r.token>last);
                last=r.token;held.add(r.token);state=r.state;break;}
            case 1:state=Logic.begin(state);locked=held.size>0;break;
            case 2:{const choices=[...held];const token=choices[rand(choices.length||1)]||0;
                if(held.delete(token))retired.push(token);if(!held.size)locked=false;
                state=Logic.release(state,token);break;}
            case 3:{const token=retired[rand(retired.length||1)]||0;
                assert.equal(Logic.release(state,token),state);break;}
            case 4:retired.push(...held);held.clear();locked=false;state=Logic.clear(state);break;
            }
            assert.deepEqual(state.leases,[...held]);assert.equal(state.locked,locked);
            assert.ok(!state.locked||state.leases.length>0);count++;
        }
    }
    assert.equal(count,65536);
});
