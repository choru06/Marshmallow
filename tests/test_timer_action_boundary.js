// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/TimerState.qml"),"utf8");
const format = fs.readFileSync(path.join(__dirname,"../companion-shell/Format.js"),"utf8");
const Format = new Function(format.replace(/^\.pragma library\s*/,"")+"\nreturn {validTimerSeconds};")();
function fixture({times, onComplete, focus=false}) {
    const names=["validMinutes","pause","resume","add","subtractMinute","tick","advanceTick","withTransition","soundAllowed","cancel"];
    const bodies=names.map(name=>{
        const start=source.indexOf("    function "+name+"("),end=source.indexOf("\n    }",start);
        assert.ok(start>=0&&end>start,name);
        return source.slice(start,end+6);
    });
    const scope={transitionGate:{busy:false,completion:null},sessionGeneration:1,endsAt:310000,lastTickAt:10000,total:300,remaining:300,
        paused:false,pausedMilliseconds:0,finished:false,focus,rest:false,lastWasFocus:false,lastWasRest:false,
        quietBefore:false,quietOwned:false,theme:{timerCompletionSound:true},writes:0,sounds:[],
        get running(){return this.endsAt>0},get active(){return this.running||this.paused},
        get canSubtractMinute(){return this.active&&this.remaining>60&&this.total>60},
        desiredOption(key){return key==="timerCompletionSound"},persist(){this.writes++},
        endFocus(){this.focus=false;return {}},
        completed(){if(onComplete)onComplete(this)},
        audibleCompleted(kind){this.sounds.push(kind)}};
    let reads=0;
    const api=new Function("scope","Format","Date","with(scope){"+bodies.join("\n")+"\nreturn {"+names.join(",")+"};}")(scope,Format,{now:()=>times[Math.min(reads++,times.length-1)]});
    return {scope,api,reads:()=>reads};
}
test("pause samples one instant even if wall clock moves between reads",()=>{
    const f=fixture({times:[70000,-3530000]});
    f.api.pause();
    assert.equal(f.reads(),1);
    assert.equal(f.scope.pausedMilliseconds,240000);
    assert.equal(f.scope.remaining,240);
    assert.equal(f.scope.writes,1);
});
test("expired edit cannot mutate a replacement created in completed signal",()=>{
    for(const name of ["pause","add","subtractMinute"]){
        const f=fixture({times:[310000],focus:true,onComplete:s=>{
            s.sessionGeneration++;s.endsAt=490000;s.lastTickAt=310000;s.total=180;s.remaining=180;
            s.finished=false;s.focus=false;s.lastWasFocus=false;s.lastWasRest=false;
        }});
        f.api[name](1);
        assert.equal(f.scope.total,180,name);
        assert.equal(f.scope.endsAt,490000,name);
        assert.equal(f.scope.paused,false,name);
        assert.equal(f.scope.writes,1,name);
        assert.deepEqual(f.scope.sounds,["focus"],name);
    }
});
test("adding time and resuming use a single timestamp",()=>{
    const f=fixture({times:[70000,-3530000]});
    f.api.add(1);
    assert.equal(f.reads(),1);
    assert.equal(f.scope.endsAt,370000);
    assert.equal(f.scope.remaining,300);
    const g=fixture({times:[70000,-3530000]});
    g.scope.endsAt=0;g.scope.paused=true;g.scope.pausedMilliseconds=240000;
    g.api.resume();
    assert.equal(g.reads(),1);
    assert.equal(g.scope.endsAt,310000);
    assert.equal(g.scope.remaining,240);
});

test("property publication cannot re-enter a partially completed session",()=>{
    for(const action of ["cancel","pause","add","subtractMinute","tick"]){
        const f=fixture({times:[310000],focus:true});
        let remaining=f.scope.remaining, attempts=0;
        Object.defineProperty(f.scope,"remaining",{get(){return remaining},set(value){
            remaining=value;
            if(value===0 && attempts++===0) f.api[action](1);
        }});
        f.api.tick(310000);
        assert.equal(f.scope.finished,true,action);
        assert.equal(f.scope.endsAt,0,action);
        assert.equal(f.scope.total,300,action);
        assert.equal(f.scope.writes,1,action);
        assert.deepEqual(f.scope.sounds,["focus"],action);
        assert.equal(f.scope.transitionGate.busy,false,action);
    }
});
test("a setting write cannot re-enter pause or cancel before the first edit commits",()=>{
    const f=fixture({times:[70000]});
    let nested=0;
    f.scope.persist=function(){this.writes++;if(nested++===0)f.api.cancel()};
    f.api.pause();
    assert.equal(f.scope.paused,true);
    assert.equal(f.scope.pausedMilliseconds,240000);
    assert.equal(f.scope.total,300);
    assert.equal(f.scope.writes,1);
    // Fresh actions after release are still accepted.
    f.api.cancel();
    assert.equal(f.scope.total,0);
    assert.equal(f.scope.writes,2);
});
