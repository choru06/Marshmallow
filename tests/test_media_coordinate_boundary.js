// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/MediaSeekBar.qml"),"utf8");
function fixture(){
    const events=[];
    const scope={paintReady:true,editing:false,invalidated:false,terminalEdit:null,coordinatePending:false,inputActive:true,
        durationKnown:true,duration:240,playhead:180,paintedPosition:0.5,media:{},currentTrackKey:"a",
        gestureMedia:null,gestureTrack:"",gestureDuration:0,draftPosition:0,movedDuringEdit:false,
        seek:{position:0.75,value:180,pressed:false},seekMotion:{spatial:true},
        positionMotion:{duration:100,running:true,to:0.75,stop(){this.running=false;events.push("stop")},
            start(){this.running=true;events.push("start")}},
        coordinateSettle:{running:false,restart(){this.running=true},stop(){this.running=false}},
        syncKnob(){},canInteractNow(){return true},interacted(){}};
    const names=["cancelEdit","beginEdit","syncPaintedPosition","resetCoordinatePlane","settleCoordinatePlane"];
    const funcs=names.map(n=>{const i=source.indexOf("    function "+n+"(");
        return i<0?"":source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    const api=new Function("scope","with(scope){"+funcs+
        ";return {beginEdit,syncPaintedPosition,settleCoordinatePlane:typeof settleCoordinatePlane==='function'?settleCoordinatePlane:null,dispatch:function(body){eval(body)}}}")(scope);
    function event(name){
        const m=source.match(new RegExp("^    on"+name+"Changed: (.*)$","m"));
        assert.ok(m,name);
        const body=m[1].endsWith("{") ? source.slice(m.index+m[0].length-m[1].length,
            source.indexOf("\n    }",m.index)+6) : m[1];
        api.dispatch(body);
    }
    return {scope,api,event,events};
}
test("a track or player identity change stops old interpolation and follows same-turn observations",()=>{
    for(const name of ["CurrentTrackKey","Media"]){
        const {scope:s,event,api}=fixture();
        event(name);
        assert.equal(s.positionMotion.running,false);
        assert.equal(s.coordinatePending,true);
        s.playhead=15;s.duration=300;s.seek.position=0.75;
        event("Playhead");
        assert.equal(s.paintedPosition,0.05);
        api.syncPaintedPosition(false);
        assert.equal(s.paintedPosition,0.05);
        assert.equal(s.positionMotion.running,false);
    }
});
test("a new edit owns the new coordinate plane without waiting for the coalescer",()=>{
    const {scope:s,event,api}=fixture();
    event("CurrentTrackKey");
    assert.equal(s.coordinateSettle.running,true);
    assert.equal(api.beginEdit(),true);
    assert.equal(s.coordinatePending,false);
    assert.equal(s.coordinateSettle.running,false);
    s.seek.position=0.2;s.seek.pressed=true;
    api.syncPaintedPosition(false);
    assert.equal(s.paintedPosition,0.2);
    api.settleCoordinatePlane();
    assert.equal(s.paintedPosition,0.2,"a retired callback cannot disturb the new press");
});
test("same-plane updates keep the existing animation; invalidated gestures cannot be restored",()=>{
    const {scope:s,event,api}=fixture();
    s.positionMotion.running=false;
    api.syncPaintedPosition(false);
    assert.equal(s.positionMotion.running,true);
    s.editing=true;
    event("CurrentTrackKey");
    assert.equal(s.invalidated,true);
    assert.equal(api.beginEdit(),false);
    assert.equal(s.positionMotion.running,false);
    assert.equal(s.coordinatePending,true);
});

test("duration revisions snap even without a contact and restore ordinary interpolation after settle",()=>{
    const {scope:s,event,api}=fixture();
    s.duration=120;s.playhead=30;
    event("Duration");
    assert.equal(s.coordinatePending,true);
    assert.equal(s.paintedPosition,0.25);
    s.seek.position=0.25;
    api.settleCoordinatePlane();
    assert.equal(s.coordinatePending,false);
    s.seek.position=0.5;
    api.syncPaintedPosition(false);
    assert.equal(s.positionMotion.running,true);
    assert.equal(s.positionMotion.to,0.5);
});
