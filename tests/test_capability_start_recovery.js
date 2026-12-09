// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/CapabilityMonitor.qml"), "utf8");
function run(source, rejectCount, completed=false) {
    const methods = [...source.matchAll(/^    function (\w+)\([^]*?^    }/gm)];
    const scope = {state:{complete:completed}, running:false, attempts:0, refreshQueued:false, probePending:false, probeGate:{phase:"idle"},
        standaloneMode:true, backoff:[2000,4000,8000,15000,30000,60000],
        retry:{interval:0, armed:false, stop(){this.armed=false}, restart(){this.armed=true}},
        request:{calls:0,start(){return ++this.calls>rejectCount}},
        Quickshell:{shellPath:x=>x},ActionQueue:{capabilities:()=>({complete:false})}};
    Object.assign(scope,new Function("scope","with(scope){"+methods.map(x=>x[0]).join("\n")+";return {"+methods.map(x=>x[1]).join(",")+"};}")(scope));
    scope.probe(completed);
    const delays=[];
    while(scope.retry.armed && delays.length<10){delays.push(scope.retry.interval);scope.probe(false);}
    return {calls:scope.request.calls,delays,attempts:scope.attempts,complete:scope.state.complete};
}
function cases(source) {
    const a=run(source,1), b=run(source,99), c=run(source,1,true), d=run(source,0);
    return [a.calls===2&&a.delays.join()==="2000",b.calls===7&&b.delays.join()==="2000,4000,8000,15000,30000,60000",c.calls===2&&!c.complete,d.calls===1&&d.delays.length===0];
}
test("production state transitions recover deterministically", () => {
    assert.deepEqual(cases(source), [true,true,true,true]);
});
