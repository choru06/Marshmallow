// Execute the actual QML navigation functions against deterministic host/player fixtures.
const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../qml/VideoPlayer.qml"),"utf8");
function fixture(source, unavailable, count=5, current=0) {
    const pending=[], calls=[], played=[];
    const state={queue:Array.from({length:count},(_,i)=>({path:"/"+i+".avi"})),
        currentIndex:current,generation:0,navigationEpoch:0,markers:["old marker"],
        statusText:"",autoNext:true,loopActive:false,loaded:current>=0,
        reviewDialog:{visible:false},MediaPlayer:{EndOfMedia:7},
        host:{videoSource(index){
            calls.push(index);
            return unavailable.has(index)?{ok:false,error:"unavailable "+index}:{ok:true,value:"/"+index+".avi"};
        }},
        player:{mediaStatus:7,source:"",stop(){},play(){played.push(this.source)}},
        output:{clearOutput(){}},clearReviewDraft(){},clearLoop(){},resetSubtitles(){},
        Qt:{callLater(fn){pending.push(fn)}},qsTr(text){return text.includes("%1")?{arg(n){return text.replace("%1",String(n))}}:text}};
    const names=["cancelNavigation","playIndex","tryPlayIndex","step","advanceNavigation"];
    const body=names.map(name=>{
        const start=source.indexOf("    function "+name+"(");
        return start<0?"":source.slice(start,source.indexOf("\n    }",start)+6);
    }).join("\n");
    const api=new Function("state","with(state){"+body+";return {playIndex,step:typeof step==='function'?step:(d)=>playIndex(currentIndex+d),cancelNavigation:typeof cancelNavigation==='function'?cancelNavigation:()=>{}}}")(state);
    function drain(){
        let n=0;
        while(pending.length){
            assert.ok(++n<=count+1,"bounded navigation");
            pending.shift()();
        }
    }
    return {state,calls,played,pending,api,drain};
}

test("forward and backward navigation skip unavailable entries but direct activation does not",()=>{
    const f=fixture(source,new Set([1,2]));
    assert.equal(f.api.playIndex(1),false);
    assert.equal(f.state.currentIndex,0);
    assert.equal(f.state.statusText,"unavailable 1");
    assert.deepEqual(f.state.markers,["old marker"]);
    assert.equal(f.api.step(1,false),true);
    assert.deepEqual(f.calls,[1,1]);
    assert.equal(f.pending.length,1);
    f.drain();
    assert.deepEqual(f.calls,[1,1,2,3]);
    assert.equal(f.state.currentIndex,3);
    assert.deepEqual(f.played,["/3.avi"]);
    assert.ok(f.state.statusText.includes("2개"));
    assert.deepEqual(f.state.markers,[]);
    assert.equal(f.api.step(-1,false),true);
    f.drain();
    assert.equal(f.state.currentIndex,0);
    assert.deepEqual(f.played,["/3.avi","/0.avi"]);
});

test("all missing entries stop at the boundary and preserve the current review clip",()=>{
    const f=fixture(source,new Set(Array.from({length:128},(_,i)=>i)),128);
    assert.equal(f.api.step(1,true),true);
    f.drain();
    assert.equal(f.calls.length,127);
    assert.deepEqual(f.calls,Array.from({length:127},(_,i)=>i+1));
    assert.equal(f.state.currentIndex,0);
    assert.deepEqual(f.state.markers,["old marker"]);
    assert.deepEqual(f.played,[]);
    assert.ok(f.state.statusText.includes("없습니다"));
    assert.equal(f.api.step(-1,false),false);
});

test("later traversal is retired by an explicit selection, queue mutation or navigation cancellation",()=>{
    for(const change of [
        f=>f.api.playIndex(4),
        f=>{f.state.queue[2]={path:"/replacement.avi"};},
        f=>{f.state.queue.pop();},
        f=>f.api.cancelNavigation()
    ]){
        const f=fixture(source,new Set([1]));
        assert.equal(f.api.step(1,false),true);
        change(f);
        const before=f.calls.slice();
        f.drain();
        assert.deepEqual(f.calls,before);
        assert.ok(!f.played.includes("/2.avi"));
    }
});

test("automatic traversal respects review, loop, current media state and auto-next policy",()=>{
    for(const change of [
        s=>{s.reviewDialog.visible=true;},
        s=>{s.loopActive=true;},
        s=>{s.autoNext=false;},
        s=>{s.player.mediaStatus=0;}
    ]){
        const f=fixture(source,new Set([1]));
        change(f.state);
        assert.equal(f.api.step(1,true),false);
        assert.deepEqual(f.calls,[]);
        const g=fixture(source,new Set([1]));
        assert.equal(g.api.step(1,true),true);
        change(g.state);
        g.drain();
        assert.deepEqual(g.calls,[1]);
        assert.deepEqual(g.played,[]);
    }
});

test("initial navigation can recover from a missing first row without wrapping",()=>{
    const f=fixture(source,new Set([0,1]),4,-1);
    assert.equal(f.api.step(1,false),true);
    f.drain();
    assert.equal(f.state.currentIndex,2);
    assert.deepEqual(f.calls,[0,1,2]);
    assert.deepEqual(f.played,["/2.avi"]);
});
