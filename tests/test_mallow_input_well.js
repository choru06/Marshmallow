// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../apps/native/qml/Marshmallow/Kit/MallowInputWell.qml"), "utf8");
function extract(name){
    const m=source.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
    assert.ok(m,name);return m[0];
}
function fixture(){
    const s={ready:true,animateFinish:true,lipTarget:0,lipDepth:1,
        theme:{releaseMs:280,pressMs:90},
        finishClock:{running:false,duration:0,to:0,stop(){this.running=false},start(){this.running=true}}};
    vm.runInContext(extract("syncLip"),vm.createContext(s));return s;
}
test("focus shortens the edge, recovery uses release, reversal starts from the current depth",()=>{
    const s=fixture();s.syncLip(false);
    assert.equal(s.finishClock.running,true);assert.equal(s.finishClock.duration,90);
    s.lipDepth=.4;s.lipTarget=1;s.syncLip(false);
    assert.equal(s.finishClock.duration,280);assert.equal(s.finishClock.to,1);
    assert.equal(s.lipDepth,.4);
    s.lipTarget=0;s.syncLip(false);
    assert.equal(s.finishClock.to,0);assert.equal(s.lipDepth,.4);
});
test("policy interruption stops the writer and restores exact semantic pose",()=>{
    const s=fixture();s.syncLip(false);s.lipDepth=.6;
    s.animateFinish=false;s.syncLip(true);
    assert.equal(s.finishClock.running,false);assert.equal(s.lipDepth,0);
    s.lipTarget=1;s.syncLip(false);
    assert.equal(s.lipDepth,1);assert.equal(s.finishClock.running,false);
    s.animateFinish=true;s.lipTarget=0;s.theme.pressMs=NaN;s.syncLip(false);
    assert.equal(s.lipDepth,0);assert.equal(s.finishClock.running,false);
});
test("zero or invalid material values never produce unbounded finish",()=>{
    const ctx=vm.createContext({});vm.runInContext(extract("finishAmount"),ctx);
    for(const x of [-100,-1,0,.1,10,50,99,100,200,NaN,Infinity,undefined,null,"60"])
        assert.equal(ctx.finishAmount(x),Number.isFinite(x)?Math.max(0,Math.min(100,x))/100:0);
});
