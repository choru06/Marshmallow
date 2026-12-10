// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/KineticDriver.qml"),"utf8");

// Execute the actual QML JavaScript functions with a synchronous property
// notification/clock stand-in. Qt Quick Test separately exercises real Qt.
function block(src,start) {
    let depth=0;
    for(let i=start;i<src.length;i++){
        if(src[i]==="{")depth++;
        else if(src[i]==="}" && --depth===0)return src.slice(start+1,i);
    }
    throw Error("missing closing brace");
}

function harness(src) {
    const direct=src.includes("property bool running: false");
    const logical=direct||src.includes("running: driving");
    const callbacks={samples:[],running:[]};
    const Motion={
        samplePlan(p,ms){return !p.duration||ms>=p.duration?p.to:p.from+(p.to-p.from)*ms/p.duration},
        samplePlanVelocity(){return 0},
        bounded(v,f,lo,hi){return Number.isFinite(v)?Math.max(lo,Math.min(hi,v)):f}
    };
    const values={generation:0,clockGeneration:-1,terminalGeneration:-1,phase:0,
        plans:[],milliseconds:0,playbackMilliseconds:0,driving:false,running:false,velocities:[],Motion};
    let phaseHook=()=>{};
    let clockRunning=false;
    function notify(before) {
        const now=logical?(direct?values.running:values.driving):clockRunning;
        if(before!==now)for(const f of callbacks.running.slice())f(now);
    }
    const s=new Proxy(values,{
        get(target,key){if(key==="running")return logical?(direct?target.running:target.driving):clockRunning;return target[key]},
        set(target,key,value){
            const before=logical?(direct?target.running:target.driving):clockRunning, previous=target[key];
            target[key]=value;
            if(key==="phase"&&previous!==value)phaseHook();
            if(key==="driving"||key==="running")notify(before);
            return true;
        }
    });
    values.root=s;
    values.sampled=sample=>{for(const f of callbacks.samples.slice())f(sample)};
    function setClock(value){
        const before=logical?(direct?values.running:values.driving):clockRunning;
        clockRunning=value;
        notify(before);
    }
    values.clock={get running(){return clockRunning},start(){setClock(true)},stop(){setClock(false)}};
    for(const match of src.matchAll(/^    function (\w+)\(([^)]*)\)\s*\{/gm)){
        const code=block(src,match.index+match[0].length-1);
        values[match[1]]=Function("s","return function("+match[2]+"){with(s){"+code+"}}")(s);
    }
    const phase=src.match(/^    onPhaseChanged: (.+)$/m)[1];
    phaseHook=Function("s","with(s){"+phase+"}").bind(null,s);
    const finish=src.match(/onFinished:\s*(\{|[^\n]+)/);
    const finishCode=finish[1]==="{"?block(src,finish.index+finish[0].length-1):finish[1];
    return {s,callbacks,advance:p=>{s.phase=p},
        complete(){s.phase=1;setClock(false);Function("s","with(s){"+finishCode+"}")(s)}};
}
const plan=(from,to,duration=120)=>({from,to,duration});
test("terminal pose is published once and then the logical run retires",()=>{
    const h=harness(source),samples=[];
    h.callbacks.samples.push(v=>samples.push(v[0]));
    h.s.start([plan(1,2)]);
    h.advance(.5);
    h.complete();
    assert.deepEqual(samples,[1,1.5,2]);
    assert.equal(h.s.running,false);
    assert.equal(h.s.plans.length,0);
});
test("a restart from runningChanged during explicit stop keeps the newer plan",()=>{
    const h=harness(source),next=plan(10,20);
    h.s.start([plan(0,1)]);
    let once=true;
    h.callbacks.running.push(running=>{if(!running&&once){once=false;h.s.start([next])}});
    h.s.stop();
    assert.equal(h.s.running,true);
    assert.equal(h.s.plans[0],next);
    assert.equal(h.s.milliseconds,120);
    h.complete();
    assert.equal(h.s.running,false);
});
test("completion cannot sample or clear a plan started by a running observer",()=>{
    const h=harness(source),samples=[],next=plan(10,20);
    h.callbacks.samples.push(v=>samples.push(v[0]));
    h.s.start([plan(0,1)]);
    let once=true;
    h.callbacks.running.push(running=>{if(!running&&once){once=false;h.s.start([next])}});
    h.complete();
    assert.equal(h.s.running,true);
    assert.equal(h.s.plans[0],next);
    assert.deepEqual(samples,[0,1,10]);
    h.complete();
    assert.deepEqual(samples,[0,1,10,20]);
});
test("a terminal sample and a zero-duration sample may replace the plan synchronously",()=>{
    for(const duration of [0,120]){
        const h=harness(source),samples=[],next=plan(10,20);
        h.callbacks.samples.push(v=>{samples.push(v[0]);if(v[0]===1)h.s.start([next])});
        h.s.start([plan(0,1,duration)]);
        if(duration)h.complete();
        assert.equal(h.s.running,true);
        assert.equal(h.s.plans[0],next);
        assert.equal(samples.at(-1),10);
        h.complete();
        assert.equal(samples.at(-1),20);
    }
});
test("a nested stop in the initial sample prevents clock start",()=>{
    const h=harness(source);
    h.callbacks.samples.push(()=>h.s.stop());
    h.s.start([plan(1,2)]);
    assert.equal(h.s.running,false);
    assert.equal(h.s.plans.length,0);
    assert.equal(h.s.milliseconds,0);
});

test("running notification is a stored property, not a binding that reenters itself",()=>{
    assert.ok(source.includes("property bool running: false"));
    assert.ok(!source.includes("running: driving"));
});
