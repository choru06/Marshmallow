// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/MediaState.qml"),"utf8");
function fixture(change) {
    function player() {
        return {isPlaying:true,canTogglePlaying:true,canGoNext:true,canGoPrevious:true,
            position:30,calls:[],togglePlaying(){this.calls.push("toggle")},
            next(){this.calls.push("next")},previous(){this.calls.push("previous")},
            seek(value){this.calls.push(value)}};
    }
    const a=player(),b=player(),s={player:a,players:[a,b],trackKey:"A:1",duration:240,durationRevision:0,
        canToggle:true,canNext:true,canPrevious:true,canSetPosition:true,canSeek:true,
        rememberPlayer(){change(s,a,b)}};
    const names=["currentTransport","toggle","next","previous","seekTo","seekBy"];
    const funcs=names.map(n=>{const i=source.indexOf("    function "+n+"(");return i<0?"":source.slice(i,source.indexOf("\n    }",i)+6)}).join("\n");
    const api=new Function("s","with(s){"+funcs+";return {toggle,next,previous,seekTo,seekBy}}")(s);
    return {a,b,s,api};
}
test("transport never redirects to a replacement player during remembrance",()=>{
    for(const command of ["toggle","next","previous","seekTo","seekBy"]){
        const {a,b,api}=fixture((s,a,b)=>{s.player=b;s.trackKey="B:1"});
        api[command](10);
        assert.deepEqual(a.calls,[]);assert.deepEqual(b.calls,[]);
        assert.equal(a.position,30);assert.equal(b.position,30);
    }
});
test("track or capability loss invalidates the original operation",()=>{
    for(const command of ["toggle","next","previous","seekTo","seekBy"]){
        const {a,api}=fixture(s=>{s.trackKey="A:2"});
        api[command](10);
        assert.deepEqual(a.calls,[]);assert.equal(a.position,30);
    }
    const f=fixture((s,a)=>{a.isPlaying=false});
    f.api.toggle();assert.deepEqual(f.a.calls,[]);
    const g=fixture((s,a)=>{a.canGoNext=false});
    g.api.next();assert.deepEqual(g.a.calls,[]);
    const h=fixture(s=>{s.canSetPosition=false});
    assert.equal(h.api.seekTo(10),false);assert.equal(h.a.position,30);
});
test("relative seek reads live position without transferring to a new track",()=>{
    const {a,b,s,api}=fixture(()=>{});
    Object.defineProperty(a,"position",{get(){s.player=b;s.trackKey="B:1";return 30},set(){throw Error("stale write")}});
    assert.equal(api.seekBy(10),false);
    assert.equal(b.position,30);assert.deepEqual(b.calls,[]);
});
test("unchanged player still receives each transport operation",()=>{
    const {a,api}=fixture(()=>{});
    for(const c of ["toggle","next","previous"])api[c]();
    assert.deepEqual(a.calls,["toggle","next","previous"]);
    assert.equal(api.seekTo(200),true);assert.equal(a.position,200);
    assert.equal(api.seekBy(10),true);assert.equal(a.position,210);
});


test("absolute and relative seek reject changed duration even for the same track",()=>{
    for(const command of ["seekTo","seekBy"]){
        for(const restored of [false,true]){
            const {a,api}=fixture(s=>{s.duration=120;s.durationRevision++;if(restored){s.duration=240;s.durationRevision++}});
            assert.equal(api[command](200),false);
            assert.equal(a.position,30);
            assert.deepEqual(a.calls,[]);
        }
    }
});
test("position getter cannot reinterpret a relative seek with a changed coordinate system",()=>{
    for(const losePosition of [false,true]){
        const {a,s,api}=fixture(()=>{});
        let writes=0;
        Object.defineProperty(a,"position",{get(){if(losePosition)s.canSetPosition=false;else{s.duration=120;s.durationRevision++}return 30},set(){writes++}});
        assert.equal(api.seekBy(10),false);
        assert.equal(writes,0);
        assert.deepEqual(a.calls,[]);
    }
});
test("stable unsupported position still permits relative seek, but not a changed route during remembrance",()=>{
    const stable=fixture(()=>{});
    stable.s.canSetPosition=false;
    assert.equal(stable.api.seekBy(-15),true);
    assert.deepEqual(stable.a.calls,[-15]);
    const changed=fixture(s=>{s.canSetPosition=true});
    changed.s.canSetPosition=false;
    assert.equal(changed.api.seekBy(-15),false);
    assert.deepEqual(changed.a.calls,[]);
    const unavailable=fixture(()=>{});
    unavailable.a.position=NaN;
    assert.equal(unavailable.api.seekBy(15),true);
    assert.deepEqual(unavailable.a.calls,[15]);
});
