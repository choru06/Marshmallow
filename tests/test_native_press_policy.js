// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const src=fs.readFileSync(path.join(__dirname,"../apps/native/qml/Marshmallow/Kit/MallowPressMotion.qml"),"utf8");
function fixture(options={}) {
    const clock=()=>({running:true,stop(){this.running=false},start(){this.running=true},easing:{}});
    const s=vm.createContext({initialized:true,pressed:false,active:true,spatial:true,target:0,progress:.7,
        rimAllowed:true,hoverTarget:0,hoverProgress:.8,theme:{pressMs:90,releaseMs:280},
        clock:clock(),hoverClock:clock(),...options});
    for(const name of ["retarget","retargetHover","settle"]){
        const body=src.match(new RegExp("    function "+name+"\\([^]*?\\n    }"));
        // settle is intentionally a compact one-line function.
        vm.runInContext(name==="settle"?src.match(/    function settle\(\) \{[^\n]+\}/)[0]:body[0],s);
    }
    return s;
}
test("policy change retires both release writers without needing a target change",()=>{
    const event=src.match(/onPolicySignatureChanged: ([^\n]+)/)[1];
    for(const active of [false,true])for(const spatial of [false,true])
    for(const target of [0,1]) {
        const s=fixture({active,spatial,target,hoverTarget:0});
        vm.runInContext(event,s);
        assert.equal(s.clock.running,false);
        assert.equal(s.hoverClock.running,false);
        assert.equal(s.progress,target);
        assert.equal(s.hoverProgress,0);
    }
    assert.match(src,/readonly property string policySignature: JSON.stringify/);
    assert.doesNotMatch(src,/onThemeChanged: settle\(\)/);
});
test("invalid duration is settled and never starts a writer",()=>{
    for(const duration of [0,-1,NaN,Infinity,undefined,null,"280"]){
        const s=fixture({theme:{pressMs:duration,releaseMs:duration}});
        vm.runInContext("retarget(false);retargetHover(false)",s);
        assert.equal(s.clock.running,false);
        assert.equal(s.hoverClock.running,false);
        assert.equal(s.progress,0);
        assert.equal(s.hoverProgress,0);
    }
});
test("normal retarget continues smoothly until actual policy changes",()=>{
    const s=fixture();
    vm.runInContext("retarget(false);retargetHover(false)",s);
    assert.equal(s.clock.running,true);
    assert.equal(s.hoverClock.running,true);
    assert.equal(s.progress,.7);
    assert.equal(s.hoverProgress,.8);
    assert.equal(s.clock.to,0);
    assert.equal(s.hoverClock.to,0);
});
