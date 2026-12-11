// SPDX-License-Identifier: MIT
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/SwipeGesture.qml"),"utf8");
const Gesture=new Function(fs.readFileSync(path.join(__dirname,"../companion-shell/gesture.js"),"utf8").replace(/^\.pragma library\s*/,"")+"\nreturn {intent,actionVelocitySample,visualVelocitySample};")();
function fixture(){
    const timer=()=>({running:false,stop(){this.running=false},restart(){this.running=true}});
    const events=[],callbacks={};
    const s={Gesture,Qt:{Horizontal:1},axis:1,direction:0,dragThreshold:12,visualSmoothing:32,
        startTransaction:null,sampleTransaction:null,tracking:true,rejected:false,claimed:true,finishing:false,
        terminalPreparing:false,terminalRevoked:false,pressed:true,acceptedIntent:false,velocityFresh:false,
        displacement:0,speed:0,visualSpeed:0,lastPosition:0,lastMoveTime:1000,holdReadyDirection:0,
        origin:{x:100,y:80},primaryPoint:{},Date:{now:()=>1020},
        lostGrabCheck:timer(),flickFreshness:timer(),holdConfirmation:timer(),
        canceled(){events.push("cancel")}};
    const names=["update","ownsSample","clearFeedback","cancel","retireRejectedSession"];
    const code=names.map(name=>source.match(new RegExp("^    function "+name+"\\([^]*?\\n    }","m"))?.[0]||"").join("\n");
    Object.assign(s,new Function("scope","with(scope){"+code+";return {update,clearFeedback,cancel,retireRejectedSession,ownsSample:typeof ownsSample==='function'?ownsSample:null}}")(s));
    for(const k of ["acceptedIntent","speed","visualSpeed","lastPosition","lastMoveTime","velocityFresh","displacement"]){
        let v=s[k];
        Object.defineProperty(s,k,{get:()=>v,set:next=>{
            if(Object.is(v,next))return;
            v=next;
            if(callbacks[k])callbacks[k]();
        }});
    }
    return {s,events,callbacks,move(x){s.update({scenePosition:{x,y:80}})}};
}
for(const property of ["acceptedIntent","speed","visualSpeed","lastPosition","lastMoveTime","velocityFresh","displacement"]){
    test("cancellation during "+property+" leaves no retired sample state",()=>{
        const f=fixture(),s=f.s;
        f.callbacks[property]=()=>{delete f.callbacks[property];s.cancel()};
        f.move(230);
        assert.deepEqual(f.events,["cancel"]);
        assert.equal(s.rejected,true);
        assert.equal(s.acceptedIntent,false);
        assert.equal(s.claimed,false);
        for(const key of ["displacement","speed","visualSpeed","lastPosition","lastMoveTime","holdReadyDirection"])assert.equal(s[key],0,key);
        assert.equal(s.velocityFresh,false);
        assert.equal(s.flickFreshness.running,false);
        assert.equal(s.sampleTransaction,null);
        f.move(260);
        assert.equal(s.displacement,0);
    });
}
test("nested newer sample owns the final displacement",()=>{
    const f=fixture(),s=f.s;
    f.callbacks.speed=()=>{delete f.callbacks.speed;f.move(260)};
    f.move(230);
    assert.equal(s.displacement,160);
    assert.equal(s.lastPosition,160);
    assert.equal(s.sampleTransaction,null);
    assert.deepEqual(f.events,[]);
});
test("ordinary samples preserve exact translation, intent and freshness",()=>{
    const f=fixture(),s=f.s;
    f.move(230);
    assert.equal(s.displacement,130);
    assert.equal(s.lastPosition,130);
    assert.equal(s.acceptedIntent,true);
    assert.equal(s.velocityFresh,true);
    assert.equal(s.flickFreshness.running,true);
    assert.deepEqual(f.events,[]);
});
