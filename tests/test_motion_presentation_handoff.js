// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/MotionTransition.qml"),"utf8");

// Execute actual production functions, with synchronous clock/property
// signals standing in for Qt. The separate QML suite tests native delivery.
function fixture(src) {
    const changes=[];
    const runningExpression=src.match(/readonly property bool running: ([^\n]+)/)[1];
    const curve=[.2,.3,.6,.8,1,1];
    const values={initialized:true,presentationActive:true,trackingSuppressed:false,trackingActive:false,
        releasePending:false,releaseVelocity:0,retainingPresentation:false,shown:true,restingClosed:false,
        measurePaintVelocity:false,
        reveal:.45,poseX:2,poseY:12,poseScale:.96,poseRotation:0,fadeAmount:.7,
        entryX:0,entryY:20,entryScale:.9,entryRotation:0,entryFade:.4,
        exitX:0,exitY:30,exitScale:.8,exitFade:0,ordinaryDuration:300,
        ordinaryPhase:.4,ordinaryFrom:[0,0,20,.9,0],ordinaryTo:[1,0,0,1,0],
        ordinaryCurve:curve,ordinaryCurves:Array.from({length:5},()=>curve),
        anchorReveal:0,anchorX:0,anchorY:20,anchorScale:.9,anchorRotation:0,
        style:{enabled:true,spatial:true,fade:false,resolved:{transitionMomentum:1},
            duration(){return 300},transitionCurve(){return curve},bezierCurve(){return curve},fadeCurve(){return curve},
            coupledGesturePlans(from,to,velocity){return {from,to,velocity}}},
        Motion:{splineSlope(){return 1}}};
    let scope;
    const isRunning=()=>Function("s","with(s){return "+runningExpression+"}")(scope);
    Object.defineProperty(values,"running",{get:isRunning});
    let last;
    function notify(){
        const now=isRunning();
        if(now===last)return;
        last=now;
        if(!now&&!values.shown&&!values.trackingActive)values.restingClosed=true;
        changes.push({running:now,reveal:values.reveal,poseY:values.poseY,shown:values.shown});
    }
    scope=new Proxy(values,{set(t,k,v){t[k]=v;notify();return true}});
    function clock(active=false) {
        return {running:active,duration:300,easing:{},to:0,
            stop(){this.running=false;notify()},restart(){this.running=true;notify()},
            start(){this.running=true;notify()},currentVelocities(){return [1,2,3,4,5]}};
    }
    values.movement=clock(true);values.kineticMovement=clock();values.fade=clock();
    values.releaseTurn=clock();values.ordinaryClock={};
    for(const name of ["progressAnimation","xAnimation","yAnimation","scaleAnimation","rotationAnimation"])values[name]={easing:{}};
    const funcs=["stop","ordinaryVelocities","settle","moveToTarget","retainPresentation","settlePose","retarget"];
    const code=funcs.map(name=>src.match(new RegExp("^    function "+name+"\\([^]*?\\n    }","m"))?.[0]).filter(Boolean).join("\n");
    const present=funcs.filter(name=>code.includes("function "+name+"("));
    Object.assign(values,Function("scope","with(scope){"+code+"\nreturn {"+present.join(",")+"};}")(scope));
    last=isRunning();
    return {s:scope,values,changes};
}
test("ordinary reversal never publishes an idle pulse before the new clock owns the pose",()=>{
    for(const momentum of [0,1]){
        const f=fixture(source);
        f.s.style.resolved.transitionMomentum=momentum;
        f.s.shown=false;
        f.s.moveToTarget(false);
        assert.equal(f.s.running,true);
        assert.equal(f.s.reveal,.45);
        assert.equal(f.s.restingClosed,false);
        assert.deepEqual(f.changes,[]);
        assert.equal(f.s.kineticMovement.running,!!momentum);
    }
});
test("kinetic to kinetic retarget preserves presentation across the clock handoff",()=>{
    const f=fixture(source);
    f.s.movement.stop();
    f.s.kineticMovement.start();
    f.changes.length=0;
    f.s.shown=false;f.s.moveToTarget(false);
    assert.equal(f.s.kineticMovement.running,true);
    assert.equal(f.s.running,true);
    assert.deepEqual(f.changes,[]);
});
test("settle announces idle only after all terminal geometry is published",()=>{
    const f=fixture(source);
    f.s.shown=false;f.s.settle();
    assert.equal(f.s.running,false);
    assert.equal(f.s.reveal,0);
    assert.equal(f.s.poseY,30);
    assert.deepEqual(f.changes,[{running:false,reveal:0,poseY:30,shown:false}]);
});
test("a resting disabled transition does not manufacture a running episode",()=>{
    const f=fixture(source);
    f.s.movement.stop();f.changes.length=0;
    f.s.style.enabled=false;
    f.s.shown=false;f.s.moveToTarget(false);
    assert.equal(f.s.running,false);assert.equal(f.s.reveal,0);
    assert.deepEqual(f.changes,[]);
});
test("a pending gesture release retains the same presentation until its replacement starts",()=>{
    const f=fixture(source);
    f.s.releasePending=true;
    f.s.movement.stop();f.changes.length=0;
    f.s.shown=false;f.s.moveToTarget(false);
    assert.equal(f.s.releasePending,false);
    assert.equal(f.s.running,true);
    assert.deepEqual(f.changes,[]);
});
