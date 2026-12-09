// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const qml = fs.readFileSync(path.join(__dirname, "../companion-shell/VolumeState.qml"), "utf8");
const logicSource = fs.readFileSync(path.join(__dirname, "../companion-shell/AudioDeviceLogic.js"), "utf8");
const Logic = new Function(logicSource.replace(/^\.pragma library\s*$/m, "") + "\nreturn {percent,percentValue};")();
function fixture() {
    const out = {id:1,ready:true,audio:{volume:0.5,muted:false}};
    const mic = {id:2,ready:true,audio:{volume:0.4,muted:true}};
    const Pipewire = {ready:true, defaultAudioSink:out, defaultAudioSource:mic};
    const s = {Pipewire, Logic, snapshot:null, outputNodes:[out],sourceNodes:[mic],sinkEpoch:0,sourceEpoch:0,
        sinkSelectionBusy:false,sourceSelectionBusy:false,selectionGate:{sink:null,source:null}};
    const binding = name => {
        const m = qml.match(new RegExp("^    readonly property (?:var|bool|int) "+name+": (.+)$","m"));
        return new Function("s","with(s){return "+m[1]+";}");
    };
    for (const name of ["sink","source","sinkReady","sourceReady","fallbackSound","percent","ready","muted"])
        Object.defineProperty(s,name,{get:()=>binding(name)(s)});
    Object.defineProperties(s,{
        micPercent:{get:()=>{const m=qml.match(/readonly property int micPercent: \{([\s\S]*?)\n    \}/);return new Function("s","with(s){"+m[1]+"}")(s);}},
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

test("unknown gain never becomes a valid level or stale fallback, and mute is independent",()=>{
    for(const invalid of [NaN,Infinity,-Infinity,-0.01,21474836.48,1e100]){
        const {s,out,mic}=fixture();
        s.snapshot={sound:{value:75,muted:false},mic:{available:true,value:60,muted:true}};
        out.audio.volume=invalid;mic.audio.volume=invalid;
        assert.equal(s.percent,-1);assert.equal(s.ready,false);assert.equal(s.micPercent,-1);
        assert.equal(s.requestSound("sound","up"),null);
        assert.equal(s.requestSound("sound","down"),null);
        assert.equal(s.requestSound("mic-volume","25"),null);
        const receipt=s.requestSound("sound","mute");
        assert.equal(s.soundObservation(receipt).matches,true);
        assert.equal(s.soundObservation(receipt).value.sound,null);
        const gain=s.requestSound("volume","30");
        assert.equal(s.soundObservation(gain).matches,true);
        assert.equal(s.percent,30);
        out.audio.volume=invalid;
        assert.equal(s.soundObservation(gain).matches,false);
        assert.equal(s.soundObservation(gain).value.sound,null);
    }
});
test("bridge fallback validates range before conversion to QML int",()=>{
    const {s,change}=fixture();
    change(()=>s.Pipewire.ready=false);
    for(const invalid of [null,"75",true,-1,Infinity,2147483648]){
        s.snapshot={sound:{value:invalid},mic:{available:true,value:invalid}};
        assert.equal(s.percent,-1);assert.equal(s.ready,false);assert.equal(s.micPercent,-1);
    }
    s.snapshot={sound:{value:125.3},mic:{available:true,value:80.6}};
    assert.equal(s.percent,125);assert.equal(s.ready,true);assert.equal(s.micPercent,81);
});
