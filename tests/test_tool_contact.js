// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname, "../companion-shell/ToolPage.qml"), "utf8");
function fixture(){
    const s={interactionLocks:0,holdLocked:false,revealPending:false,followFocus:true,alignTallOnReveal:true,requests:0,
        scroll:{dragging:false,cancels:0,cancelFlick(){this.cancels++}},
        holdDelay:{running:false,restart(){this.running=true},stop(){this.running=false}},
        revealAfterLayout(){s.requests++}};
    Object.defineProperty(s,"interactionLocked",{get(){return s.interactionLocks>0}});
    const ctx=vm.createContext(s);
    for(const name of ["acquireScrollLock","lockHold","releaseScrollLock","suspendFollowingFocus"]){
        const m=qml.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,name);vm.runInContext(m[0],ctx);
    }
    return s;
}
test("held input defers reveal until the final holder releases",()=>{
    const s=fixture();s.acquireScrollLock(false);
    assert.equal(s.holdLocked,false);assert.equal(s.holdDelay.running,true);
    s.revealPending=true;s.lockHold();s.acquireScrollLock(true);s.releaseScrollLock();
    assert.equal(s.holdLocked,true);assert.equal(s.requests,0);
    s.releaseScrollLock();assert.equal(s.holdLocked,false);assert.equal(s.requests,1);
    assert.equal(s.interactionLocks,0);
});
test("immediate slider hold and stale timer are bounded",()=>{
    const s=fixture();s.releaseScrollLock();s.lockHold();
    assert.equal(s.interactionLocks,0);assert.equal(s.holdLocked,false);
    s.acquireScrollLock(true);assert.equal(s.holdLocked,true);assert.equal(s.scroll.cancels,1);
    s.releaseScrollLock();assert.equal(s.holdLocked,false);
});
test("a genuine scroll clears pending reveal and cannot turn into a delayed hold",()=>{
    const s=fixture();s.acquireScrollLock(false);s.scroll.dragging=true;
    s.revealPending=true;s.suspendFollowingFocus();s.releaseScrollLock();
    assert.equal(s.holdDelay.running,false);assert.equal(s.followFocus,false);
    assert.equal(s.revealPending,false);assert.equal(s.requests,0);
});
