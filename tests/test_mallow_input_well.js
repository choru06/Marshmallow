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
    const s={ready:true,animateFinish:true,finishAllowed:true,focused:true,lipDepth:1,
        theme:{releaseMs:280,pressMs:90},
        finishClock:{running:false,duration:0,to:0,stop(){this.running=false},start(){this.running=true}}};
    vm.runInContext(extract("syncLip"),vm.createContext(s));return s;
}
test("focus shortens the edge, recovery uses release, reversal starts from the current depth",()=>{
    const s=fixture();s.syncLip(false);
    assert.equal(s.finishClock.running,true);assert.equal(s.finishClock.duration,90);
    s.lipDepth=.4;s.focused=false;s.syncLip(false);
    assert.equal(s.finishClock.duration,280);assert.equal(s.finishClock.to,1);
    assert.equal(s.lipDepth,.4);
    s.focused=true;s.syncLip(false);
    assert.equal(s.finishClock.to,0);assert.equal(s.lipDepth,.4);
});
test("policy interruption stops the writer and restores exact semantic pose",()=>{
    const s=fixture();s.syncLip(false);s.lipDepth=.6;
    s.animateFinish=false;s.syncLip(true);
    assert.equal(s.finishClock.running,false);assert.equal(s.lipDepth,0);
    s.focused=false;s.syncLip(false);
    assert.equal(s.lipDepth,1);assert.equal(s.finishClock.running,false);
    s.animateFinish=true;s.focused=true;s.theme.pressMs=NaN;s.syncLip(false);
    assert.equal(s.lipDepth,0);assert.equal(s.finishClock.running,false);
});
test("zero or invalid material values never produce unbounded finish",()=>{
    const ctx=vm.createContext({});vm.runInContext(extract("finishAmount"),ctx);
    for(const x of [-100,-1,0,.1,10,50,99,100,200,NaN,Infinity,undefined,null,"60"])
        assert.equal(ctx.finishAmount(x),Number.isFinite(x)?Math.max(0,Math.min(100,x))/100:0);
});

test("the recessed rim has a shared bounded depth on both axes",()=>{
    const ctx=vm.createContext({});vm.runInContext(extract("edgePose"),ctx);
    for(const w of [0,1,7.9,8,12,48,320,1920,NaN,Infinity])
    for(const h of [0,1,7.9,8,12,48,320,1920,NaN,Infinity])
    for(const p of [-1,0,.002,.003,.2,.5,1,2,NaN,Infinity]){
        const a=ctx.edgePose(w,h,p);
        const visible=Number.isFinite(w)&&w>=8&&Number.isFinite(h)&&h>=8
            &&Number.isFinite(p)&&p>.002;
        assert.equal(a.visible,visible);
        assert.ok(a.vertical>=0&&a.vertical<=.15);
        assert.ok(a.horizontal>=0&&a.horizontal<=.12);
        assert.ok(a.opacity>=0&&a.opacity<=1);
        if(visible){
            assert.ok(a.vertical*h<=4+1e-10);
            assert.ok(a.horizontal*w<=4+1e-10);
            assert.ok(a.vertical*h>0&&a.horizontal*w>0);
        }else assert.equal(a.opacity,0);
    }
});
test("policy invalidation observes timing and paint budget, not a colour-only theme change",()=>{
    assert.match(source,/onFinishPolicyChanged: syncLip\(true\)/);
    const signature=source.match(/readonly property string finishPolicy: JSON.stringify\(\[([^]*?)\]\)/)[1];
    assert.match(signature,/finishAllowed/);assert.match(signature,/animateFinish/);
    assert.match(signature,/theme.pressMs/);assert.match(signature,/theme.releaseMs/);
    assert.doesNotMatch(signature,/theme.(?:view|ink|accent|radius|glossStrength|textureStrength)/);
    assert.doesNotMatch(source,/onThemeChanged: syncLip/);
    assert.match(source,/width >= 12 && Number.isFinite\(height\) && height >= 12/);
});
