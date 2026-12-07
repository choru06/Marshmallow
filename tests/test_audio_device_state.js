// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/AudioDeviceState.qml"), "utf8");
const logicSource = fs.readFileSync(path.join(__dirname, "../companion-shell/AudioDeviceLogic.js"), "utf8");
const Logic = new Function(logicSource.replace(/^\.pragma library\s*$/m, "")
    + "\nreturn {hardwareDevices, playbackStreams, deviceLabel, liveNode, adjustableNode};")();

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
    const state = {Pipewire, Logic, outputRequest: null, inputRequest: null, outputMessage: "", inputMessage: ""};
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
test("deadline uses the latest observed default rather than reporting an already completed change as failure", () => {
    const f = fixture();
    assert.ok(f.state.select(true, f.headset));
    f.Pipewire.defaultAudioSink = f.headset;
    f.state.expired(true);
    assert.equal(f.state.outputRequest, null);
    assert.equal(f.state.outputMessage, "");
});

/* The quick picker uses the shared VolumeState, not the detail panel.
 * Exercise its actual QML methods with a controllable provider and timer. */
function quickOutputFixture(quickSource) {
    const first = node(101), second = node(102);
    const Pipewire = {ready:true, defaultAudioSink:first, nodes:{values:[first,second]},
        preferredDefaultAudioSink:null};
    const state = {Pipewire, outputSelectionBusy:false, pendingSink:null, outputSelectionMessage:"",
        outputChoiceRevision:1, outputSelectionDeadline:{running:false,
            restart(){ this.running=true; }, stop(){ this.running=false; }}};
    Object.defineProperties(state,{
        sink:{get:()=>Pipewire.defaultAudioSink},
        sinkReady:{get:()=>!!Pipewire.defaultAudioSink},
        outputNodes:{get:()=>Pipewire.ready ? Pipewire.nodes.values : []},
        outputChoicesAvailable:{get:()=>Pipewire.ready},
        sourceReady:{get:()=>false}
    });
    const starts = [...quickSource.matchAll(/^    function (\w+)\(/gm)];
    const bodies = starts.map(match => {
        const start=match.index, lineEnd=quickSource.indexOf("\n",start);
        const end=quickSource.slice(start,lineEnd).trimEnd().endsWith("}") ? lineEnd
            : quickSource.indexOf("\n    }",start)+6;
        return quickSource.slice(start,end);
    });
    Object.assign(state,new Function("state","with (state) {\n"+bodies.join("\n")
        +"\nreturn {"+starts.map(m=>m[1]).join(",")+"}; }")(state));
    return {state,Pipewire,first,second,row:{native:true,id:102,index:1,revision:1}};
}

function quickOutputTests(quickSource) {
    test("quick output choice waits for observed identity, blocks concurrent output edits, and tolerates temporary null", () => {
        const f=quickOutputFixture(quickSource), s=f.state;
        assert.equal(s.selectSinkChoice(f.row),true);
        assert.equal(f.Pipewire.preferredDefaultAudioSink,f.second);
        assert.equal(s.outputSelectionBusy,true);
        assert.equal(s.outputSelectionDeadline.running,true);
        assert.equal(s.sink,f.first);
        assert.equal(s.requestSound("volume","80"),null);
        assert.equal(s.requestSound("sound","mute"),null);
        assert.equal(f.first.audio.volume,0.5);
        assert.equal(f.first.audio.muted,false);
        assert.equal(s.selectSink(f.first.id),false);
        f.Pipewire.defaultAudioSink=null;
        s.observeOutputSelection();
        assert.equal(s.outputSelectionBusy,true);
        f.Pipewire.defaultAudioSink=f.second;
        s.observeOutputSelection();
        assert.equal(s.outputSelectionBusy,false);
        assert.equal(s.outputSelectionMessage,"");
        assert.equal(s.outputSelectionDeadline.running,false);
        assert.equal(s.requestSound("volume","80").node,f.second);
    });

    test("quick output rejects a stale row and a recycled device cannot confirm the old choice", () => {
        const f=quickOutputFixture(quickSource), s=f.state;
        assert.equal(s.selectSinkChoice(f.row),true);
        const replacement=node(102);
        f.Pipewire.nodes.values=[f.first,replacement];
        s.outputChoiceRevision++;
        f.Pipewire.defaultAudioSink=replacement;
        s.observeOutputSelection();
        assert.equal(s.outputSelectionBusy,false);
        assert.ok(s.outputSelectionMessage.includes("사라"));
        f.Pipewire.preferredDefaultAudioSink=null;
        assert.equal(s.selectSinkChoice(f.row),false);
        assert.equal(f.Pipewire.preferredDefaultAudioSink,null);
        assert.equal(s.selectSinkChoice({...f.row,revision:2}),true);
        assert.equal(f.Pipewire.preferredDefaultAudioSink,null,"already current: no write");
    });

    test("quick output timeout, loss of provider and write exception remain visible and retryable", () => {
        const f=quickOutputFixture(quickSource),s=f.state;
        assert.equal(s.selectSinkChoice(f.row),true);
        s.expireOutputSelection();
        assert.equal(s.outputSelectionBusy,false);
        assert.ok(s.outputSelectionMessage.includes("확인"));
        assert.equal(s.sink,f.first);
        assert.equal(s.selectSinkChoice(f.row),true);
        f.Pipewire.ready=false;
        s.observeOutputSelection();
        assert.equal(s.outputSelectionBusy,false);
        assert.ok(s.outputSelectionMessage.includes("사라"));
        f.Pipewire.ready=true;
        Object.defineProperty(f.Pipewire,"preferredDefaultAudioSink",{set(){throw Error("gone");}});
        assert.equal(s.selectSinkChoice(f.row),false);
        assert.equal(s.outputSelectionBusy,false);
        assert.ok(s.outputSelectionMessage.includes("실패"));
    });

    test("quick output can choose a real listed device without an existing default", () => {
        const f=quickOutputFixture(quickSource), s=f.state;
        f.Pipewire.defaultAudioSink=null;
        assert.equal(s.selectSinkChoice(f.row),true);
        assert.equal(s.outputSelectionBusy,true);
        f.Pipewire.defaultAudioSink=f.second;
        s.expireOutputSelection();
        assert.equal(s.outputSelectionMessage,"");
        assert.equal(s.outputSelectionBusy,false);
    });
}
quickOutputTests(fs.readFileSync(path.join(__dirname, "../companion-shell/VolumeState.qml"), "utf8"));
