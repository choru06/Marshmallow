// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname,"../companion-shell/ToolWell.qml"),"utf8");
const source = qml.match(/    function syncLip\([^]*?\n    }/)[0];
function fixture() {
    const s={ready:true,materialAllowed:true,contactClear:true,lipDepth:0,
        motion:{spatial:true,time:260,duration(){return this.time}},
        recovery:{running:false,duration:0,to:0,stop(){this.running=false},start(){this.running=true}}};
    vm.runInContext(source,vm.createContext(s));return s;
}
test("only a valid release animates the existing well edge",()=>{
    const s=fixture();
    s.syncLip(false);assert.equal(s.recovery.running,true);
    assert.equal(s.recovery.duration,260);assert.equal(s.recovery.to,1);
    s.lipDepth=.4;s.contactClear=false;s.syncLip(false);
    assert.equal(s.recovery.running,false);assert.equal(s.lipDepth,0);
    s.contactClear=true;s.syncLip(false);assert.equal(s.recovery.running,true);
    s.materialAllowed=false;s.syncLip(true);
    assert.equal(s.recovery.running,false);assert.equal(s.lipDepth,0);
    s.materialAllowed=true;s.syncLip(true);
    assert.equal(s.recovery.running,false);assert.equal(s.lipDepth,1);
});
test("all policy transitions settle exactly, including invalid durations",()=>{
    for(const allowed of [false,true])for(const clear of [false,true])
    for(const spatial of [false,true])for(const time of [-1,0,1,260,NaN,Infinity])
    for(const depth of [0,.4,1])for(const immediate of [false,true]){
        const s=fixture();s.materialAllowed=allowed;s.contactClear=clear;
        s.motion.spatial=spatial;s.motion.time=time;s.lipDepth=depth;s.syncLip(immediate);
        const target=allowed&&clear?1:0;
        const animate=!immediate&&target===1&&spatial&&Number.isFinite(time)&&time>0&&depth!==1;
        assert.equal(s.recovery.running,animate);
        assert.equal(s.lipDepth,animate?depth:target);
    }
});
