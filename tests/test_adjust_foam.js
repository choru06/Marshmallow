// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/AdjustRow.qml"), "utf8");
function extract(name) {
    const m = source.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}", "m"));
    assert.ok(m, name);
    return m[0];
}
function fixture() {
    const queue = new Set();
    const s = {pressed:true,pointerArmed:true,releasePending:false,pointerInvalidated:false,
        terminalWriting:false,keyWriting:false,editEpoch:{},pointerContract:"first",contactEpoch:1,releaseEpoch:-1,value:2,commits:0};
    s.row = {syncingValue:false,presentationActive:true,enabled:true,visible:true,value:1,editContract:"first",
        reconcile(){if(!s.pressed && !s.releasePending)s.value=s.row.value},
        settled(v){s.commits++;s.row.value=v}};
    function timer(callback) {
        return {restart(){queue.add(callback)},stop(){queue.delete(callback)}};
    }
    s.terminalTimer=timer(()=>s.pointerInvalidated?s.finishCancelled():s.finishRelease());
    s.reconcileTimer=timer(()=>s.row.reconcile());
    const ctx = vm.createContext(s);
    for (const name of ["cancelPointer","finishCancelled","finishRelease","commit"])
        vm.runInContext(extract(name),ctx);
    const handler = source.match(/            onPressedChanged: \{([^]*?)\n            \}/)[1];
    s.changePressed = value => {s.pressed=value;vm.runInContext(handler,ctx)};
    s.drain = () => {while(queue.size){const f=queue.values().next().value;queue.delete(f);f();}};
    return s;
}
test("cancelled press restores actual setting on release, without writing", () => {
    const s=fixture();
    s.cancelPointer();s.drain();
    assert.equal(s.pointerInvalidated,true);
    s.value=1.5;
    s.commit();
    s.changePressed(false);s.drain();
    assert.equal(s.value,1);assert.equal(s.commits,0);assert.equal(s.pointerInvalidated,false);
    s.changePressed(true);s.value=2;s.changePressed(false);s.drain();
    assert.equal(s.row.value,2);assert.equal(s.commits,1);
});
test("release queued before concealment cannot commit even after re-show", () => {
    const s=fixture();
    s.changePressed(false);
    s.row.presentationActive=false;s.cancelPointer();
    s.row.presentationActive=true;
    s.drain();
    assert.equal(s.value,1);assert.equal(s.commits,0);
});
test("rail response is bounded and neutral with no pressure or stretch", () => {
    const ctx=vm.createContext({});
    vm.runInContext(extract("foamRailHeight"),ctx);
    for(let i=-20;i<=60;i++)for(const stretch of [-1,0,.005,.015,.035,.1,NaN,Infinity]){
        const h=ctx.foamRailHeight(i/40,stretch);
        assert.ok(Number.isFinite(h)&&h>=6&&h<=8);
        if(i<=0 || !(stretch>0 && Number.isFinite(stretch))) assert.equal(h,6);
    }
    assert.equal(ctx.foamRailHeight(1,.035),8);
});

test("retargeted release is rejected even before its binding notification", () => {
    const s=fixture();
    s.changePressed(false);
    s.row.editContract="second";
    s.drain();
    assert.equal(s.commits,0);assert.equal(s.value,1);
});
test("an older terminal timer cannot settle a newer contact", () => {
    const s=fixture();
    s.changePressed(false);
    s.changePressed(true);s.value=3;
    s.drain();
    assert.equal(s.commits,0);
    assert.equal(s.pointerArmed,true);
    s.changePressed(false);s.drain();
    assert.equal(s.commits,1);assert.equal(s.row.value,3);
});
