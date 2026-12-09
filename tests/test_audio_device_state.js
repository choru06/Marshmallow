// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/AudioDeviceState.qml"), "utf8");
const logicSource = fs.readFileSync(path.join(__dirname, "../companion-shell/AudioDeviceLogic.js"), "utf8");
const Logic = new Function(logicSource.replace(/^\.pragma library\s*$/m, "")
    + "\nreturn {hardwareDevices, playbackStreams, deviceLabel, liveNode, adjustableNode, percent, percentValue};")();

function node(id, fields = {}) {
    return Object.assign({id, name: "node-" + id, ready: true, isStream: false, isSink: true,
        properties: {}, audio: {volume: 0.5, muted: false}}, fields);
}
function fixture() {
    const speaker = node(1), headset = node(2), mic = node(3, {isSink: false}),
        otherMic = node(4, {isSink: false}), stream = node(5, {isSink: false, isStream: true}),
        capture = node(6, {isSink: true, isStream: true});
    const Pipewire = {ready: true, nodes: {values: [speaker, headset, mic, otherMic, stream, capture]},
        defaultAudioSink: speaker, defaultAudioSource: mic,
        preferredDefaultAudioSink: null, preferredDefaultAudioSource: null};
    const state = {Pipewire, Logic, outputRequest: null, inputRequest: null, outputMessage: "", inputMessage: "", selectionGate: {output:null,input:null}};
    for (const name of ["outputVerify", "inputVerify"])
        state[name] = {running: false, restart() { this.running = true; }, stop() { this.running = false; }};
    Object.defineProperties(state, {
        ready: {get: () => Pipewire.ready},
        nodes: {get: () => Pipewire.ready ? Pipewire.nodes.values : []},
        outputs: {get: () => Logic.hardwareDevices(state.nodes, true)},
        inputs: {get: () => Logic.hardwareDevices(state.nodes, false)},
        defaultSink: {get: () => Pipewire.defaultAudioSink},
        defaultSource: {get: () => Pipewire.defaultAudioSource},
        defaultSinkId: {get: () => Pipewire.defaultAudioSink?.id ?? null},
        defaultSourceId: {get: () => Pipewire.defaultAudioSource?.id ?? null}
    });
    // Use the exact QML method bodies, including future helpers.
    const functions = [...source.matchAll(/^    function (\w+)\([^\n]*\) \{[\s\S]*?(?:\n    \}|\}[^\S\n]*(?=\n))/gm)];
    // Single-line helpers must not consume the following multi-line function.
    const starts = [...source.matchAll(/^    function (\w+)\(/gm)];
    const bodies = starts.map(match => {
        const start = match.index, lineEnd = source.indexOf("\n", start);
        const end = source.slice(start, lineEnd).trimEnd().endsWith("}") ? lineEnd : source.indexOf("\n    }", start) + 6;
        return source.slice(start, end);
    });
    assert.ok(functions.length && starts.length);
    Object.assign(state, new Function("state", "with (state) {\n" + bodies.join("\n")
        + "\nreturn {" + starts.map(m => m[1]).join(",") + "}; }")(state));
    return {state, Pipewire, speaker, headset, mic, otherMic, stream, capture};
}

test("a disconnected device cannot be selected even when its numeric ID is reused", () => {
    const f = fixture(), replacement = node(f.headset.id);
    f.Pipewire.nodes.values = [f.speaker, replacement, f.mic, f.otherMic, f.stream];
    assert.equal(f.state.select(true, f.headset), false);
    assert.equal(f.Pipewire.preferredDefaultAudioSink, null);
    assert.equal(f.state.select(true, replacement), true);
    assert.equal(f.Pipewire.preferredDefaultAudioSink, replacement);
});
test("a replacement with the same ID cannot confirm the removed device", () => {
    const f = fixture(), replacement = node(f.headset.id);
    assert.ok(f.state.select(true, f.headset));
    assert.ok(f.state.select(false, f.otherMic));
    f.Pipewire.nodes.values = [f.speaker, replacement, f.mic, f.otherMic];
    f.Pipewire.defaultAudioSink = replacement;
    f.state.check(true);
    assert.equal(f.state.outputRequest, null);
    assert.ok(f.state.outputMessage.includes("분리"));
    assert.equal(f.state.inputRequest.id, f.otherMic.id);
    f.Pipewire.defaultAudioSource = f.otherMic;
    f.state.check(false);
    assert.equal(f.state.inputRequest, null);
    assert.equal(f.state.inputMessage, "");
});
test("selection of an actual replacement is not suppressed by the old default ID", () => {
    const f = fixture(), replacement = node(f.speaker.id);
    f.Pipewire.nodes.values = [replacement, f.mic];
    assert.ok(f.state.select(true, replacement));
    assert.equal(f.Pipewire.preferredDefaultAudioSink, replacement);
    f.Pipewire.defaultAudioSink = replacement;
    f.state.check(true);
    assert.equal(f.state.outputRequest, null);
    assert.equal(f.state.outputMessage, "");
});
test("mic changes cannot modify an old default, or either mic during input selection", () => {
    const f = fixture();
    assert.ok(f.state.select(false, f.otherMic));
    assert.equal(f.state.setNodeVolume(f.mic, 95), false);
    assert.equal(f.state.toggleNodeMute(f.otherMic), false);
    assert.equal(f.mic.audio.volume, 0.5);
    assert.equal(f.otherMic.audio.muted, false);
    f.Pipewire.defaultAudioSource = f.otherMic;
    f.state.check(false);
    assert.equal(f.state.setNodeVolume(f.mic, 95), false);
    assert.ok(f.state.setNodeVolume(f.otherMic, 35));
    assert.ok(f.state.toggleNodeMute(f.otherMic));
    assert.equal(f.otherMic.audio.volume, 0.35);
    assert.equal(f.otherMic.audio.muted, true);
});
test("removed, capture and disconnected nodes reject all writes; a live playback stream still works", () => {
    const f = fixture(), replacement = node(f.stream.id, {isSink: false, isStream: true});
    f.Pipewire.nodes.values = [f.speaker, f.mic, replacement, f.capture];
    assert.equal(f.state.setNodeVolume(f.stream, 100), false);
    assert.equal(f.state.toggleNodeMute(f.capture), false);
    assert.ok(f.state.setNodeVolume(replacement, 25));
    assert.ok(f.state.toggleNodeMute(replacement));
    assert.equal(replacement.audio.volume, 0.25);
    assert.equal(replacement.audio.muted, true);
    f.Pipewire.ready = false;
    assert.equal(f.state.setNodeVolume(replacement, 100), false);
    assert.equal(f.state.toggleNodeMute(f.mic), false);
    assert.equal(f.stream.audio.volume, 0.5);
    assert.equal(f.capture.audio.muted, false);
});
test("quick output choice can retry after a failed preference write", () => {
    const qml = fs.readFileSync(path.join(__dirname, "../companion-shell/VolumeState.qml"), "utf8");
    const names = ["requestSound", "sinkSelectionLive", "finishSinkSelection", "observeSinkSelection", "selectOutputNode"];
    const functions = names.map(name => {
        const start = qml.indexOf("    function " + name + "(");
        const end = qml.indexOf("\n    }", start);
        assert.ok(start >= 0 && end > start);
        return qml.slice(start, end + 6);
    });
    const speaker = node(101), headset = node(102);
    const Pipewire = {};
    Object.defineProperty(Pipewire, "preferredDefaultAudioSink", {
        configurable: true,
        set() { throw Error("provider rejected the write"); }
    });
    const timer = {running: false, restart() { this.running = true; }, stop() { this.running = false; }};
    const state = {Pipewire, Logic, sink: speaker, sinkReady: true, outputSelectionAvailable: true,
        outputNodes: [speaker, headset], selectionGate: {source: null, sink: null},
        sinkSelectionBusy: false, pendingSink: null, sinkEpoch: 0,
        sinkSelectionMessage: "", sinkSelectionDeadline: timer};
    Object.assign(state, new Function("state", "with (state) {\n" + functions.join("\n")
        + "\nreturn {" + names.join(",") + "}; }")(state));
    assert.equal(state.selectOutputNode(headset), false);
    assert.equal(state.sinkSelectionBusy, false);
    assert.equal(state.pendingSink, null);
    assert.equal(timer.running, false);
    assert.match(state.sinkSelectionMessage, /실패/);

    Object.defineProperty(Pipewire, "preferredDefaultAudioSink", {value: null, writable: true});
    assert.equal(state.selectOutputNode(headset), true);
    assert.equal(Pipewire.preferredDefaultAudioSink, headset);
    assert.equal(state.requestSound("volume", "80"), null);
    assert.equal(speaker.audio.volume, 0.5);
    state.sink = headset;
    state.observeSinkSelection();
    assert.equal(state.sinkSelectionBusy, false);
    assert.equal(state.sinkSelectionMessage, "");
    assert.equal(state.requestSound("volume", "80").node, headset);
});

test("deadline uses the latest observed default rather than reporting an already completed change as failure", () => {
    const f = fixture();
    assert.ok(f.state.select(true, f.headset));
    f.Pipewire.defaultAudioSink = f.headset;
    f.state.expired(true);
    assert.equal(f.state.outputRequest, null);
    assert.equal(f.state.outputMessage, "");
});

function onSet(obj,key,callback) {
    let value=obj[key];
    Object.defineProperty(obj,key,{configurable:true,get:()=>value,set(next){value=next;callback(next);}});
}
test("selection retires on transient removal during pending publication",()=>{
    const f=fixture();let writes=0;
    onSet(f.Pipewire,"preferredDefaultAudioSink",()=>writes++);
    onSet(f.state,"outputRequest",request=>{
        if(!request)return;
        const nodes=f.Pipewire.nodes.values;
        f.Pipewire.nodes.values=nodes.filter(n=>n!==f.headset);
        f.state.check(true);
        f.Pipewire.nodes.values=nodes;
        f.state.check(true);
    });
    assert.equal(f.state.select(true,f.headset),false);
    assert.equal(writes,0);
    assert.equal(f.state.outputRequest,null);
    assert.equal(f.state.outputVerify.running,false);
});
test("a nested same-direction selection cannot overwrite the outer transaction",()=>{
    const f=fixture(),other=node(8);f.Pipewire.nodes.values.push(other);
    let nested;
    onSet(f.state,"outputRequest",request=>{
        if(request&&request.node===f.headset)nested=f.state.select(true,other);
    });
    assert.equal(f.state.select(true,f.headset),true);
    assert.equal(nested,false);
    assert.equal(f.state.outputRequest.node,f.headset);
    assert.equal(f.Pipewire.preferredDefaultAudioSink,f.headset);
    assert.equal(f.state.outputVerify.running,true);
    assert.equal(f.state.select(true,other),true,"later independent replacement still works");
    assert.equal(f.state.outputRequest.node,other);
});
test("retirement cannot clear or stop a reentrant replacement",()=>{
    const f=fixture(),other=node(8);f.Pipewire.nodes.values.push(other);
    assert.ok(f.state.select(true,f.headset));
    let nested;
    onSet(f.state,"outputRequest",request=>{if(!request)nested=f.state.select(true,other);});
    f.Pipewire.defaultAudioSink=f.headset;f.state.check(true);
    assert.equal(nested,false);
    assert.equal(f.state.outputRequest,null);
    assert.equal(f.state.outputVerify.running,false);
    assert.ok(f.state.select(true,other));
    assert.equal(f.state.outputVerify.running,true);
});
test("the other direction remains independent during pending publication",()=>{
    const f=fixture();let nested;
    onSet(f.state,"outputRequest",request=>{if(request)nested=f.state.select(false,f.otherMic);});
    assert.ok(f.state.select(true,f.headset));
    assert.equal(nested,true);
    assert.equal(f.state.inputRequest.node,f.otherMic);
    assert.equal(f.state.outputRequest.node,f.headset);
    assert.equal(f.Pipewire.preferredDefaultAudioSource,f.otherMic);
    assert.equal(f.Pipewire.preferredDefaultAudioSink,f.headset);
});

test("detailed audio selection retires transient unplug before writing preference",()=>{
    for(const sink of [true,false]){
        const f=fixture(),s=f.state,node=sink?f.headset:f.otherMic;
        const field=sink?"outputRequest":"inputRequest",other=sink?f.otherMic:f.headset;
        let value=null,nested=null,opposite=null,armed=true;
        Object.defineProperty(s,field,{get:()=>value,set:v=>{
            value=v;
            if(v&&armed){armed=false;
                nested=s.select(sink,node);
                opposite=s.select(!sink,other);
                const live=f.Pipewire.nodes.values;
                f.Pipewire.nodes.values=live.filter(n=>n!==node);s.check(sink);
                f.Pipewire.nodes.values=live;s.check(sink);
            }
        }});
        assert.equal(s.select(sink,node),false);
        assert.equal(nested,false);assert.equal(opposite,true);
        assert.equal(s.pendingFor(sink),null);
        assert.equal(f.Pipewire[sink?"preferredDefaultAudioSink":"preferredDefaultAudioSource"],null);
        assert.equal(f.Pipewire[sink?"preferredDefaultAudioSource":"preferredDefaultAudioSink"],other);
        assert.equal(s.timerFor(sink).running,false);
        assert.equal(s.pendingFor(!sink).node,other);
        assert.equal(s.select(sink,node),true);
        assert.equal(s.pendingFor(sink).node,node);
    }
});
test("observed target during publication does not write an obsolete preference",()=>{
    const f=fixture(),s=f.state;let value=null;
    Object.defineProperty(s,"outputRequest",{get:()=>value,set:v=>{
        value=v;if(v){f.Pipewire.defaultAudioSink=f.headset;s.check(true);}
    }});
    assert.equal(s.select(true,f.headset),true);
    assert.equal(f.Pipewire.preferredDefaultAudioSink,null);
    assert.equal(s.outputRequest,null);
    assert.equal(s.outputVerify.running,false);
});
test("finishing a selection cannot erase a reentrant replacement",()=>{
    const f=fixture(),s=f.state;assert.equal(s.select(true,f.headset),true);
    let value=s.outputRequest,nested=null;
    Object.defineProperty(s,"outputRequest",{get:()=>value,set:v=>{
        value=v;if(!v)nested=s.select(true,f.speaker);
    }});
    f.Pipewire.defaultAudioSink=f.headset;s.check(true);
    assert.equal(nested,false);
    assert.equal(s.outputRequest,null);
    assert.equal(s.outputVerify.running,false);
    assert.equal(s.select(true,f.speaker),true);
    assert.equal(s.outputRequest.node,f.speaker);
});
