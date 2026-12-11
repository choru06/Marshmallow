// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const src = fs.readFileSync(path.join(__dirname,"../companion-shell/MediaSeekBar.qml"),"utf8");
const timeline = fs.readFileSync(path.join(__dirname,"../companion-shell/MediaTimeline.js"),"utf8");
const Timeline = new Function(timeline.replace(/^\.pragma library\s*$/m,"") + "\nreturn {canCommit,validDestination};")();
function fixture() {
    const calls=[],first={seekTo:(position,key)=>calls.push(["first",position,key])},
        second={seekTo:(position,key)=>calls.push(["second",position,key])};
    const state={Timeline, media:first, currentTrackKey:"same", duration:240,
        editing:true, invalidated:false, movedDuringEdit:true,draftPosition:120,
        gestureMedia:first,gestureTrack:"same",gestureDuration:240,terminalEdit:null,
        seek:{value:30},paintReady:false,coordinatePending:false,
        coordinateSettle:{stop(){}}, presented:true,
        canInteractNow(){return state.presented},interacted(){}};
    let observer=null;
    for(const property of ["editing","movedDuringEdit"]){
        let value=state[property];
        Object.defineProperty(state,property,{get:()=>value,set:next=>{
            if(next===value)return;
            value=next;
            if(observer)observer(property);
        }});
    }
    for(const name of ["beginEdit","cancelEdit","finishEdit","resetCoordinatePlane"]){
        const start=src.indexOf("    function "+name+"(");
        assert.ok(start>=0,name);
        state[name]=new Function("state","with(state){return ("+
            src.slice(start,src.indexOf("\n    }",start)+6)+");}")(state);
    }
    return {state,calls,first,second,observe(fn){observer=fn}};
}
for(const property of ["editing","movedDuringEdit"]){
    for(const boundary of ["replace","restore","duration","hide","cancel"]){
        test(property+" publication: "+boundary+" revokes terminal seek",()=>{
            const f=fixture(),s=f.state;
            f.observe(p=>{
                if(p!==property)return;
                f.observe(null);
                if(boundary==="replace"||boundary==="restore"){
                    s.media=f.second;s.resetCoordinatePlane();
                    if(boundary==="restore"){s.media=f.first;s.resetCoordinatePlane();}
                }else if(boundary==="duration"){
                    s.duration=100;s.resetCoordinatePlane();
                    s.duration=240;s.resetCoordinatePlane();
                }else if(boundary==="hide"){
                    s.presented=false;s.cancelEdit();s.presented=true;
                }else s.cancelEdit();
            });
            s.finishEdit();
            assert.deepEqual(f.calls,[]);
            assert.equal(s.editing,false);
            assert.equal(s.terminalEdit,null);
            assert.equal(s.beginEdit(),true);
            s.draftPosition=80;s.movedDuringEdit=true;s.finishEdit();
            assert.deepEqual(f.calls,[[boundary==="replace"?"second":"first",80,"same"]]);
        });
    }
}
test("reentrant finish and begin cannot duplicate or replace the terminal transaction",()=>{
    const f=fixture(),s=f.state;
    let accepted;
    f.observe(p=>{
        if(p!=="editing")return;
        f.observe(null);
        s.finishEdit();
        accepted=s.beginEdit();
    });
    s.finishEdit();
    assert.equal(accepted,false);
    assert.deepEqual(f.calls,[["first",120,"same"]]);
    assert.equal(s.editing,false);
    assert.equal(s.terminalEdit,null);
});
test("ordinary and already canceled terminal paths preserve single dispatch",()=>{
    for(const invalidated of [false,true]){
        const f=fixture();
        f.state.invalidated=invalidated;
        f.state.finishEdit();f.state.finishEdit();
        assert.deepEqual(f.calls,invalidated?[]:[["first",120,"same"]]);
    }
});
