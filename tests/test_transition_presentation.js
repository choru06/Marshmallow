// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),test=require("node:test");
const fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../companion-shell/MotionTransition.qml"),"utf8");
// JS state harness: actual handler bodies, stubbed animation I/O, not Qt.
function body(marker){
    const at=source.indexOf(marker);assert.ok(at>=0,marker);
    const start=source.indexOf("{",at+marker.length);
    let depth=1,end=start+1;
    while(depth&&end<source.length){if(source[end]==="{")depth++;if(source[end]==="}")depth--;end++}
    assert.equal(depth,0);return source.slice(start+1,end-1);
}
function harness(){
    const s={initialized:true,presentationActive:true,tracking:false,trackingSuppressed:false,
        retainingPresentation:false,movement:{running:false},kineticMovement:{running:false},fade:{running:false},
        trackProgress:0,trackVelocity:2,releasePending:false,releaseVelocity:0,shown:false,restingClosed:true,
        entryX:12,entryY:0,entryScale:.9,entryRotation:0,entryFade:.7,exitX:-12,exitY:0,exitScale:.9,exitFade:.7,
        reveal:0,poseX:0,poseY:0,poseScale:1,poseRotation:0,fadeAmount:1,
        anchorX:0,anchorY:0,anchorScale:1,anchorRotation:0,anchorReveal:0,anchorFade:0,
        style:{fade:true},turns:0,stop(){},releaseTurn:{stop(){s.turns=0},restart(){s.turns++}}};
    Object.defineProperty(s,"trackingActive",{get(){return s.tracking&&!s.trackingSuppressed&&s.presentationActive}});
    const running=new Function("scope","with(scope){return "+source.match(/readonly property bool running: ([^\r\n]+)/)[1]+"}");
    Object.defineProperty(s,"running",{get(){return running(s)}});
    const run=(m,...args)=>new Function("scope","restartEntry","fresh","with(scope){"+body(m)+"}")(s,...args);
    s.captureAnchor=fresh=>run("function captureAnchor(fresh)",false,fresh);
    s.retainPresentation=()=>run("function retainPresentation()");
    s.settlePose=()=>run("function settlePose()");
    s.follow=()=>run("function follow()");s.settle=()=>run("function settle()");s.settle();
    return {s,run};
}
test("hidden contact is retired before the next fresh tracking edge",()=>{
    for(const shown of [false,true])for(let i=1;i<10;i++){
        const {s,run}=harness();
        s.tracking=true;s.trackProgress=i/10;run("onTrackingChanged: if (initialized)");assert.ok(s.reveal>0);
        s.shown=shown;s.presentationActive=false;run("onPresentationActiveChanged: if (initialized && !presentationActive)");
        assert.equal(s.trackingSuppressed,true);assert.equal(s.reveal,shown?1:0);assert.equal(s.turns,0);
        s.presentationActive=true;s.trackProgress=.9;run("function moveToTarget(restartEntry)",false);
        assert.equal(s.reveal,shown?1:0);
        s.tracking=false;run("onTrackingChanged: if (initialized)");
        assert.equal(s.trackingSuppressed,false);assert.equal(s.releasePending,false);assert.equal(s.turns,0);
        s.shown=false;s.settle();s.tracking=true;s.trackProgress=.5;run("onTrackingChanged: if (initialized)");
        assert.equal(s.reveal,.5);
        s.tracking=false;run("onTrackingChanged: if (initialized)");
        assert.equal(s.releasePending,true);assert.equal(s.turns,1);
    }
});
test("a contact that begins hidden cannot schedule a release",()=>{
    const {s,run}=harness();
    s.presentationActive=false;s.tracking=true;s.trackProgress=.8;run("onTrackingChanged: if (initialized)");
    assert.equal(s.reveal,0);assert.equal(s.trackingSuppressed,true);
    s.tracking=false;run("onTrackingChanged: if (initialized)");
    assert.equal(s.releasePending,false);assert.equal(s.turns,0);
});
