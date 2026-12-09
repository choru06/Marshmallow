// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/TimerState.qml"), "utf8");
function run(source, times, end=11000, last=1000) {
    const methods = [...source.matchAll(/^    function (\w+)\([^]*?^    }/gm)].filter(x=>["pause","tick","advanceTick","withTransition"].includes(x[1]));
    let reads=0;
    const scope={transitionGate:{busy:false,completion:null},endsAt:end,lastTickAt:last,total:10,remaining:10,paused:false,pausedMilliseconds:0,
        finished:false,focus:false,rest:false,lastWasFocus:false,lastWasRest:false,
        sessionGeneration:0,quietOwned:false,quietBefore:false,theme:{},writes:0,completions:0,
        Date:{now(){return times[Math.min(reads++,times.length-1)]}},
        persist(){this.writes++},desiredOption(){return false},soundAllowed(){return false},
        endFocus(){return {}},completed(){this.completions++},audibleCompleted(){},
        get running(){return this.endsAt>0}};
    Object.assign(scope,new Function("scope","with(scope){"+methods.map(x=>x[0]).join("\n")+";return {pause,tick};}")(scope));
    scope.pause();return {left:scope.pausedMilliseconds,paused:scope.paused,finished:scope.finished,reads,completions:scope.completions};
}
function cases(source){
    const a=run(source,[2000,0]),b=run(source,[2000,12000]),c=run(source,[500,500]),d=run(source,[11000,11000]);
    return [a.paused&&a.left===9000,b.paused&&b.left===9000,c.paused&&c.left===10000,d.finished&&!d.paused&&d.completions===1];
}
test("production state transitions recover deterministically", () => {
    assert.deepEqual(cases(source), [true,true,true,true]);
});
