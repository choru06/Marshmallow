// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const qml = fs.readFileSync(path.join(__dirname, "../companion-shell/VolumeState.qml"), "utf8");
function fixture() {
    const out = {id:1,ready:true,audio:{volume:0.5,muted:false}};
    const mic = {id:2,ready:true,audio:{volume:0.4,muted:true}};
    const Pipewire = {ready:true, defaultAudioSink:out, defaultAudioSource:mic};
    const s = {Pipewire, outputNodes:[out],sourceNodes:[mic],sinkEpoch:0,sourceEpoch:0,
        sinkSelectionBusy:false,sourceSelectionBusy:false,selectionGate:{sink:null,source:null}};
    const binding = name => {
        const m = qml.match(new RegExp("^    readonly property (?:var|bool) "+name+": (.+)$","m"));
        return new Function("s","with(s){return "+m[1]+";}");
    };
    for (const name of ["sink","source","sinkReady","sourceReady"])
        Object.defineProperty(s,name,{get:()=>binding(name)(s)});
    Object.defineProperties(s,{
        micPercent:{get:()=>s.sourceReady?Math.round(s.source.audio.volume*100):-1},
        micMuted:{get:()=>s.sourceReady && s.source.audio.muted}
    });
    const names = ["requestSound","soundObservation","setMicMuted"];
    const methods = names.map(n=>{const a=qml.indexOf("    function "+n+"(");return qml.slice(a,qml.indexOf("\n    }",a)+6);});
    Object.assign(s,new Function("s","with(s){"+methods.join("\n")+"\nreturn {"+names.join(",")+"};}")(s));
    // Model synchronous QML property notifications using actual handler
    // increments. The Qt regression drives the real bindings/signals.
    function change(fn) {
        const before = [s.sink,s.source,s.sinkReady,s.sourceReady,s.sinkSelectionBusy,s.sourceSelectionBusy];
        fn();
        const after = [s.sink,s.source,s.sinkReady,s.sourceReady,s.sinkSelectionBusy,s.sourceSelectionBusy];
        const names = ["Sink","Source","SinkReady","SourceReady","SinkSelectionBusy","SourceSelectionBusy"];
        names.forEach((n,i)=>{
            if(before[i]!==after[i] && (i<4 || after[i])) {
                const line=qml.match(new RegExp("^    on"+n+"Changed: (.+)$","m"))?.[1] || "";
                if(line.includes("sinkEpoch++")) s.sinkEpoch++;
                if(line.includes("sourceEpoch++")) s.sourceEpoch++;
            }
        });
    }
    return {s,out,mic,change};
}
test("removed default cannot write or revive receipt; unrelated direction survives",()=>{
    const {s,out,mic,change}=fixture();
    const a=s.requestSound("volume","50"), b=s.requestSound("mic-volume","40");
    change(()=>s.outputNodes=[]);
    assert.equal(s.requestSound("volume","90"),null);
    assert.equal(out.audio.volume,0.5);
    change(()=>s.outputNodes=[out]);
    assert.equal(s.soundObservation(a),null);
    assert.equal(s.soundObservation(b).matches,true);
    change(()=>s.Pipewire.ready=false);
    assert.equal(s.requestSound("mic-volume","80"),null);
    assert.equal(s.setMicMuted(false),false);
    assert.equal(mic.audio.volume,0.4);
    change(()=>s.Pipewire.ready=true);
    assert.equal(s.soundObservation(b),null);
});
test("A-B-A default transition and busy cycle retire prior receipts",()=>{
    const {s,out,change}=fixture();
    const a=s.requestSound("volume","50");
    const replacement={id:out.id,ready:true,audio:{volume:0.5,muted:false}};
    change(()=>{s.outputNodes=[out,replacement];s.Pipewire.defaultAudioSink=replacement;});
    change(()=>s.Pipewire.defaultAudioSink=out);
    assert.equal(s.soundObservation(a),null);
    const b=s.requestSound("volume","50");
    change(()=>s.sinkSelectionBusy=true);
    change(()=>s.sinkSelectionBusy=false);
    assert.equal(s.soundObservation(b),null);
    assert.equal(s.soundObservation(s.requestSound("volume","80")).matches,true);
});
test("gain setter reentrancy cannot attach a post-transition epoch",()=>{
    const {s,out,change}=fixture();
    let volume=0.5;
    Object.defineProperty(out.audio,"volume",{get:()=>volume,set:v=>{
        volume=v;change(()=>s.Pipewire.ready=false);change(()=>s.Pipewire.ready=true);
    }});
    const result=s.requestSound("volume","90");
    assert.equal(s.soundObservation(result),null);
});
