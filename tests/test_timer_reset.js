// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/TimerState.qml"),"utf8");
const format = fs.readFileSync(path.join(__dirname,"../companion-shell/Format.js"),"utf8");
const Format = new Function(format.replace(/^\.pragma library\s*/,"")+"\nreturn {validTimerSeconds};")();
function fixture(fields={}) {
    const start = source.indexOf("    function resetPaused(");
    const end = source.indexOf("\n    }",start);
    const property = /^    readonly property bool canResetPaused: (.+)$/m.exec(source);
    assert.ok(start>=0 && end>start && property,"production reset function and guard must exist");
    const scope = Object.assign({transitionGate:{busy:false,completion:null},paused:true,running:false,finished:false,total:90,pausedMilliseconds:12500,
        remaining:13,endsAt:0,focus:true,rest:false,quietClaimed:true,quietBefore:false,writes:0,
        persist(){scope.writes++;}},fields);
    const transitionStart = source.indexOf("    function withTransition(");
    const transitionEnd = source.indexOf("\n    }",transitionStart);
    const transition = transitionStart >= 0 ? source.slice(transitionStart,transitionEnd+6) : "";
    const api = new Function("scope","Format","with(scope){"+transition+";return {reset:"+source.slice(start,end+6)
        +",canReset:()=>("+property[1]+")};}")(scope,Format);
    Object.defineProperty(scope,"canResetPaused",{get:api.canReset});
    return {scope,reset:api.reset};
}
test("reset paused timer restores the current duration without restarting or changing mode",()=>{
    const {scope,reset}=fixture();
    assert.equal(reset(),true);
    assert.equal(scope.remaining,90);
    assert.equal(scope.pausedMilliseconds,90000);
    assert.equal(scope.paused,true);
    assert.equal(scope.endsAt,0);
    assert.equal(scope.focus,true);
    assert.equal(scope.quietClaimed,true);
    assert.equal(scope.quietBefore,false);
    assert.equal(scope.writes,1);
    assert.equal(reset(),false);
    assert.equal(scope.writes,1);
    const rest=fixture({focus:false,rest:true,total:180});
    assert.equal(rest.reset(),true);
    assert.equal(rest.scope.rest,true);
    assert.equal(rest.scope.pausedMilliseconds,180000);
});
test("reset is unavailable for running, finished, invalid or already reset timers",()=>{
    for(const fields of [{paused:false,running:true},{finished:true},{running:true},{total:0},{total:10801},
        {pausedMilliseconds:0},{pausedMilliseconds:NaN},{pausedMilliseconds:90000},{pausedMilliseconds:90001}]){
        const {scope,reset}=fixture(fields);
        assert.equal(reset(),false);
        assert.equal(scope.writes,0);
    }
});
