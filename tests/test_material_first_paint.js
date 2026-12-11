// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname,"../companion-shell/MaterialSurface.qml"),"utf8");
function fixture(){
    const s={firstFinishRequested:false,finishLoader:{active:false},
        firstFinishTurn:{running:false,starts:0,stops:0,
            start(){this.running=true;this.starts++},stop(){this.running=false;this.stops++}}};
    const ctx=vm.createContext(s);
    for(const n of ["queueFirstFinish","createFirstFinish"]){
        const m=qml.match(new RegExp("^( +)function "+n+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,n);vm.runInContext(m[0],ctx);
    }
    return s;
}
test("first raster creation coalesces and reads the live request on delivery",()=>{
    const s=fixture();
    s.firstFinishRequested=true;s.queueFirstFinish();s.queueFirstFinish();
    assert.equal(s.firstFinishTurn.starts,1);
    assert.equal(s.finishLoader.active,false);
    s.firstFinishRequested=false;s.queueFirstFinish();
    assert.equal(s.firstFinishTurn.running,false);
    s.createFirstFinish();assert.equal(s.finishLoader.active,false);
    s.firstFinishRequested=true;s.queueFirstFinish();
    s.createFirstFinish();assert.equal(s.finishLoader.active,true);
    s.firstFinishRequested=false;s.queueFirstFinish();
    assert.equal(s.finishLoader.active,true,"keep an existing cached raster");
    s.firstFinishRequested=true;s.queueFirstFinish();
    assert.equal(s.firstFinishTurn.starts,2);
});
test("a stale first-use delivery never allocates a withdrawn surface",()=>{
    for(const active of [false,true])for(const pending of [false,true])
    for(const requested of [false,true])for(const current of [false,true]){
        const s=fixture();s.finishLoader.active=active;s.firstFinishTurn.running=pending;
        s.firstFinishRequested=requested;s.queueFirstFinish();
        assert.equal(s.firstFinishTurn.running,!active&&requested);
        s.firstFinishRequested=current;s.createFirstFinish();
        assert.equal(s.finishLoader.active,active||current);
    }
});
