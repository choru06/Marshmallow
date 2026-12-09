// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/TouchButton.qml"),"utf8");
function fixture() {
    const events=[];
    const scope={
        availabilityReady:true, availabilityTarget:0.48, availabilityFade:true, availabilityAmount:1,
        availabilityMotion:{duration:120, to:1, stop(){events.push("stop")}, start(){events.push(["start",this.to])}}
    };
    const start=source.indexOf("    function syncAvailability(");
    const end=source.indexOf("\n    }",start);
    assert.ok(start>=0 && end>start,"owned availability animation");
    const sync=new Function("scope","with(scope){"+source.slice(start,end+6)+"\nreturn syncAvailability;}")(scope);
    return {scope,events,sync};
}
test("ordinary dim retargets from the painted amount; policy changes cancel the writer",()=>{
    const f=fixture(),s=f.scope;
    f.sync(false);
    assert.deepEqual(f.events,["stop",["start",0.48]]);
    s.availabilityAmount=0.72;
    s.availabilityTarget=1;
    s.availabilityFade=false;
    f.sync(false);
    assert.equal(s.availabilityAmount,1);
    assert.deepEqual(f.events.slice(2),["stop"]);
    s.availabilityTarget=0.48;
    f.sync(true);
    assert.equal(s.availabilityAmount,0.48);
});
test("initialization, zero duration and rest never start a stale dim",()=>{
    const f=fixture(),s=f.scope;
    s.availabilityReady=false;
    f.sync(false);
    assert.equal(f.events.length,0);
    s.availabilityReady=true;
    s.availabilityMotion.duration=0;
    f.sync(false);
    assert.equal(s.availabilityAmount,0.48);
    s.availabilityMotion.duration=120;
    f.sync(false);
    assert.deepEqual(f.events,["stop","stop"]);
});
test("the high contrast policy bypasses alpha even while the normal amount is mid-flight",()=>{
    function evaluate(prop,scope) {
        const match=source.match(new RegExp("^    "+prop+": (.*)$","m"));
        assert.ok(match,prop);
        return new Function("scope","with(scope){return "+match[1]+"}")(scope);
    }
    for(const enabled of [false,true]) for(const contrastMode of [false,true]) {
        const target=evaluate("readonly property real availabilityTarget",{enabled,contrastMode});
        assert.equal(target,enabled||contrastMode?1:0.48);
        for(const availabilityAmount of [0.48,0.72,1]) {
            assert.equal(evaluate("opacity",{contrastMode,availabilityAmount}),contrastMode?1:availabilityAmount);
        }
    }
});
