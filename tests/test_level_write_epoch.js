// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/LevelBar.qml"),"utf8");
const geometry = fs.readFileSync(path.join(__dirname,"../companion-shell/LevelGeometry.js"),"utf8");
const Geometry = new Function(geometry.replace(/^\.pragma library\s*$/m,"")+"\nreturn {rememberWrite, steppedValue, wheelStream};")();
function fixture() {
    const writes=[];
    let notify=null;
    const state={Geometry,Qt:{KeypadModifier:8,ControlModifier:4,NoModifier:0,NoButton:0,
        Key_Left:1,Key_Right:2,Key_Up:3,Key_Down:4,Key_Home:5,Key_End:6,Key_PageUp:7,Key_PageDown:9,Key_A:10},mirrored:false, targetKey:"A",
        level:30,value:30,sent:30,unconfirmed:[],held:false,contactActive:false,
        inputEpoch:{},publishingWrite:false,resettingInput:false,
        from:0,to:100,stepSize:5,wheelRemainder:0,wheelChannel:"",wheelDevice:null,
        grab:{dragging:false,jumped:false,scrolling:false,pressed:false},
        whileDragging:{stop(){}},echoWait:{running:false,stop(){this.running=false},restart(){this.running=true;if(notify)notify("timer")}},
        canInteractNow(){return true},syncGrip(){},settled(amount){writes.push([state.targetKey,amount])}};
    for(const key of ["value","sent","unconfirmed","wheelChannel","wheelDevice","wheelRemainder"]){
        let v=state[key];
        Object.defineProperty(state,key,{get:()=>v,set:next=>{
            if(v===next)return;
            v=next;
            if(notify)notify(key);
        }});
    }
    for(const name of ["canWrite","canStartInput","cancelGesture","resetTarget","showReported","stepBy","commit","resetWheel","handleWheel","adjustmentKey","handleKeyPress","handleKeyRelease"]){
        const start=source.indexOf("    function "+name+"(");
        if(start<0)continue;
        state[name]=new Function("state","with(state){return ("+source.slice(start,source.indexOf("\n    }",start)+6)+");}")(state);
    }
    const event=()=>({modifiers:0,buttons:0,angleDelta:{x:0,y:120},pixelDelta:{x:0,y:0},inverted:false,accepted:false});
    return {state,writes,event,observe(fn){notify=fn},replace(restore=false){
        state.targetKey="B";state.level=60;state.resetTarget();
        if(restore){state.targetKey="A";state.level=30;state.resetTarget();}
    }};
}
for(const property of ["value","sent","unconfirmed","timer","wheelChannel"]){
    for(const restore of [false,true])test(property+" publication retires stale write (restore="+restore+")",()=>{
        const f=fixture(),s=f.state;
        f.observe(p=>{if(p===property){f.observe(null);f.replace(restore)}});
        if(property==="value"||property==="wheelChannel")s.handleWheel(f.event(),{});
        else {s.value=75;s.commit();}
        assert.deepEqual(f.writes,[]);
        assert.equal(s.sent,s.level);
        assert.deepEqual(s.unconfirmed,[]);
        assert.equal(s.echoWait.running,false);
        s.stepBy(1);
        assert.deepEqual(f.writes,[[restore?"A":"B",s.level+5]]);
    });
}
test("cancel during keyboard publication revokes echo reservation",()=>{
    const f=fixture(),s=f.state;
    s.value=75;
    f.observe(p=>{if(p==="sent"){f.observe(null);s.cancelGesture()}});
    s.commit();
    assert.deepEqual(f.writes,[]);
    assert.equal(s.sent,30);
    assert.deepEqual(s.unconfirmed,[]);
    s.stepBy(1);
    assert.deepEqual(f.writes,[["A",35]]);
});
test("reentrant commit cannot dispatch a second command",()=>{
    const f=fixture(),s=f.state;
    s.value=75;
    f.observe(p=>{if(p==="sent"){f.observe(null);s.value=80;s.commit()}});
    s.commit();
    assert.deepEqual(f.writes,[["A",75]]);
});
test("normal keyboard and wheel write once and deduplicate",()=>{
    const f=fixture(),s=f.state;
    s.stepBy(1);s.commit();s.handleWheel(f.event(),{});
    assert.deepEqual(f.writes,[["A",35],["A",40]]);
    assert.deepEqual(s.unconfirmed,[35,40]);
    assert.equal(s.echoWait.running,true);
});

test("native arrows are explicitly owned before value publication and mirrored",()=>{
    for(const mirrored of [false,true]){
        const f=fixture(),s=f.state;
        s.mirrored=mirrored;
        const key={key:s.Qt.Key_Right,modifiers:0,accepted:false};
        f.observe(p=>{if(p==="value"){f.observe(null);f.replace(false)}});
        s.handleKeyPress(key);
        assert.equal(key.accepted,true);
        assert.deepEqual(f.writes,[]);
        assert.equal(s.value,60);
        s.handleKeyPress(key);
        assert.deepEqual(f.writes,[["B",mirrored?55:65]]);
    }
});
test("modified adjustment keys and unrelated release cannot alter a pointer contact",()=>{
    const f=fixture(),s=f.state;
    const press={key:s.Qt.Key_Right,modifiers:s.Qt.ControlModifier,accepted:false};
    s.handleKeyPress(press);
    assert.equal(press.accepted,true);
    assert.equal(s.value,30);
    s.contactActive=true;
    const release={key:s.Qt.Key_A,accepted:false};
    s.handleKeyRelease(release);
    assert.equal(release.accepted,true);
    press.modifiers=0;
    s.handleKeyPress(press);
    assert.deepEqual(f.writes,[]);
    assert.equal(s.value,30);
    s.contactActive=false;
    const unrelated={key:s.Qt.Key_A,accepted:false};
    s.handleKeyRelease(unrelated);
    assert.equal(unrelated.accepted,false);
});
