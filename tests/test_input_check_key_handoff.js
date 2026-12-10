// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const cardSource = fs.readFileSync(path.join(__dirname, "../companion-shell/InputCheckCard.qml"),"utf8");
const logicSource = fs.readFileSync(path.join(__dirname, "../companion-shell/InputCheckLogic.js"),"utf8");
const logic = new Function(logicSource.replace(/^\.pragma library\s*$/m,"") + "\nreturn {fresh, freshTouch, clearTouch, releaseKeys, keySource, keyContact, observePointer, observePointers, wheelDirections};")();
const Qt = {NoModifier:0, KeypadModifier:16, ShiftModifier:1, ControlModifier:2, AltModifier:4,
    LeftButton:1, RightButton:2, MiddleButton:4, BackButton:8, ForwardButton:16};
function fixture() {
    let observation=logic.fresh(), sources=[], keyState={observation,sources}, notify=null, observe=null;
    const publishedKeys = {};
    Object.defineProperties(publishedKeys,{
        observation:{get:()=>observation,set:v=>{const prior=observation; observation=v; if(prior!==v && observe)observe();}},
        sources:{get:()=>sources,set:v=>{const prior=sources; sources=v; if(prior!==v && notify)notify();}}
    });
    const ctx=vm.createContext({
        Logic:logic, Qt, publishedKeys, testing:true, windowActive:true, testPad:{activeFocus:true},
        keyGroup:"basic", sessionGeneration:0, touchObservation:logic.freshTouch(), penObservation:[],
        keyId:key=>key===65?"a":key===37?"left":""
    });
    Object.defineProperties(ctx, {
        observation:{get:()=>publishedKeys.observation},
        heldKeySources:{get:()=>publishedKeys.sources},
        keyState:{get:()=>keyState,set:v=>{keyState=v;}}
    });
    for (const name of ["handleKey","publishKeyState","releaseHeldKeys","retireContacts","newSession","recordClick","recordDoubleClick","recordWheel"]) {
        const at=cardSource.indexOf("    function "+name+"(");
        if(at>=0)vm.runInContext(cardSource.slice(at,cardSource.indexOf("\n    }",at)+6),ctx);
    }
    return {ctx, onPublish(fn){notify=fn;}, onObservation(fn){observe=fn;}, key(scan,key,down,repeat=false,modifiers=0){
        const event={nativeScanCode:scan,key,modifiers,isAutoRepeat:repeat,accepted:false};
        ctx.handleKey(event,down);
        return event.accepted;
    }};
}
test("accepted physical source owns repeat after semantic and modifier changes; fresh chords pass through",()=>{
    const f=fixture();
    assert.equal(f.key(30,65,true),true);
    assert.equal(f.key(30,0,true,true,Qt.ControlModifier),true);
    assert.equal(f.key(30,37,true,true,Qt.ControlModifier),true);
    assert.equal(f.key(31,65,true,false,Qt.ControlModifier),false);
    assert.equal(f.key(31,0,true),false);
    assert.deepEqual(Array.from(f.ctx.observation.seen),["a"]);
    assert.deepEqual(Array.from(f.ctx.observation.held),["a"]);
    assert.equal(f.key(30,0,false,true,Qt.ControlModifier),true);
    assert.equal(f.key(30,0,false,false,Qt.ControlModifier),true);
    assert.equal(f.ctx.heldKeySources.length,0);
    assert.equal(f.ctx.observation.held.length,0);
    assert.equal(f.key(30,37,true),true);
    assert.deepEqual(Array.from(f.ctx.observation.held),["left"]);
});
test("reset during source publication cannot revive an earlier key in the fresh diagnostic session",()=>{
    const f=fixture();
    f.onPublish(()=>{
        f.onPublish(null);
        f.ctx.newSession();
    });
    assert.equal(f.key(30,65,true),true);
    assert.equal(f.ctx.heldKeySources.length,0);
    assert.equal(f.ctx.observation.held.length,0);
    assert.equal(f.ctx.observation.seen.length,0);
    assert.equal(f.key(30,65,false),false);
    assert.equal(f.key(30,65,true),true);
    assert.deepEqual(Array.from(f.ctx.observation.held),["a"]);
});
test("pointer observations preserve held key identity and clear only held state on focus loss",()=>{
    const f=fixture();
    f.key(30,65,true);
    f.ctx.recordClick(Qt.RightButton);
    f.ctx.recordDoubleClick(Qt.LeftButton);
    const wheel={angleDelta:{x:120,y:-120},pixelDelta:{x:0,y:0},accepted:false};
    f.ctx.recordWheel(wheel);
    assert.equal(wheel.accepted,true);
    assert.deepEqual(Array.from(f.ctx.observation.pointer),["left-click","right-click","wheel-down","wheel-left","double-click"]);
    assert.equal(f.ctx.heldKeySources.length,1);
    f.ctx.releaseHeldKeys();
    assert.equal(f.ctx.heldKeySources.length,0);
    assert.equal(f.ctx.observation.held.length,0);
    assert.deepEqual(Array.from(f.ctx.observation.seen),["a"]);
    assert.equal(f.ctx.observation.pointer.length,5);
});

test("reset during observation publication retires the pending source publication",()=>{
    const f=fixture();
    f.onObservation(()=>{
        f.onObservation(null);
        f.ctx.newSession();
    });
    assert.equal(f.key(30,65,true),true);
    assert.equal(f.ctx.heldKeySources.length,0);
    assert.equal(f.ctx.observation.held.length,0);
    assert.equal(f.ctx.observation.seen.length,0);
    assert.equal(f.key(30,65,false),false);
    assert.equal(f.key(30,37,true),true);
    assert.deepEqual(Array.from(f.ctx.observation.held),["left"]);
});
test("repeat does not republish the same source or fixed observation",()=>{
    const f=fixture(); let sources=0,observations=0;
    f.onPublish(()=>sources++); f.onObservation(()=>observations++);
    assert.equal(f.key(30,65,true),true);
    assert.equal(f.key(30,65,true,true),true);
    assert.equal(f.key(30,65,false,true),true);
    assert.equal(sources,1);
    assert.equal(observations,1);
    assert.equal(f.key(30,65,false),true);
    assert.equal(sources,2);
    assert.equal(observations,2);
});

test("a reset from the observation notification cannot publish the retired source afterward",()=>{
    const f=fixture();
    let reset=false;
    f.onObservation(()=>{
        if(reset || !f.ctx.observation.held.length) return;
        reset=true;
        f.ctx.newSession();
    });
    assert.equal(f.key(30,65,true),true);
    assert.equal(reset,true);
    assert.equal(f.ctx.heldKeySources.length,0);
    assert.equal(f.ctx.observation.held.length,0);
    assert.equal(f.ctx.observation.seen.length,0);
    assert.equal(f.key(30,65,false),false);
    f.onObservation(null);
    assert.equal(f.key(30,65,true),true);
    assert.equal(f.ctx.heldKeySources.length,1);
});
