// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname,"../companion-shell/FocusScrollView.qml"),"utf8");
function fixture(){
    const s={visible:true,enabled:true,presentationActive:true,interactionLocked:true,topPending:false,revealPending:false,
        alignTallOnReveal:true,followFocus:true,
        flickable:{contentY:110,originY:10,cancels:0,cancelFlick(){this.cancels++}},
        revealTimer:{running:true,restart(){this.running=true},stop(){this.running=false}}};
    const ctx=vm.createContext(s);
    for(const name of ["scrollToTop","scheduleReveal","suspendFocusFollowing"]){
        const m=qml.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,name);vm.runInContext(m[0],ctx);
    }
    const handler=qml.match(/    onInteractionLockedChanged: \{([^]*?)\n    \}/)[1];
    s.release=()=>{s.interactionLocked=false;vm.runInContext("(function(){"+handler+"})()",ctx)};
    return s;
}
test("explicit reset wins over coalesced focus reveal only at final release",()=>{
    const s=fixture();s.scrollToTop();
    assert.equal(s.topPending,true);assert.equal(s.flickable.contentY,110);
    assert.equal(s.flickable.cancels,0);assert.equal(s.revealTimer.running,false);
    s.scheduleReveal();assert.equal(s.revealPending,true);
    s.release();assert.equal(s.flickable.contentY,10);assert.equal(s.flickable.cancels,1);
    assert.equal(s.topPending,false);assert.equal(s.revealPending,false);
});
test("a deliberate scroll withdraws deferred navigation and stays in place",()=>{
    const s=fixture();s.scrollToTop();s.scheduleReveal();s.suspendFocusFollowing();
    s.release();assert.equal(s.flickable.contentY,110);
    assert.equal(s.revealTimer.running,false);assert.equal(s.followFocus,false);
});
test("a live focus-only reveal queues once at the boundary",()=>{
    const s=fixture();s.revealTimer.stop();s.scheduleReveal();
    assert.equal(s.revealPending,true);assert.equal(s.revealTimer.running,false);
    s.release();assert.equal(s.revealPending,false);assert.equal(s.revealTimer.running,true);
});
