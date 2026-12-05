// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQml
import Quickshell.Services.Pipewire
import "AudioDeviceLogic.js" as Logic

// Output/input device choice and per-app volume, straight from PipeWire. It
// exists only while the control center's sound-device section is open, so the
// tracker binds devices and app streams only for that time. Pure PipeWire: the
// same in the standalone and the Plasma session.
QtObject {
    id: state
    readonly property bool ready: Pipewire.ready === true
    readonly property var nodes: ready && Pipewire.nodes ? (Pipewire.nodes.values || []) : []
    readonly property var outputs: Logic.hardwareDevices(nodes, true)
    readonly property var inputs: Logic.hardwareDevices(nodes, false)
    readonly property var streams: Logic.playbackStreams(nodes)
    readonly property var defaultSink: ready ? Pipewire.defaultAudioSink : null
    readonly property var defaultSource: ready ? Pipewire.defaultAudioSource : null
    readonly property var defaultSinkId: defaultSink ? defaultSink.id : null
    readonly property var defaultSourceId: defaultSource ? defaultSource.id : null

    // How long PipeWire may take to report the new default before the choice
    // is reported as failed. Bluetooth profile switches can take a moment.
    property int verifyTimeout: 4000
    // {sink: bool, id: int, label: string} while a choice waits for PipeWire.
    property var pending: null
    readonly property bool pendingOutput: !!pending && pending.sink === true
    readonly property bool pendingInput: !!pending && pending.sink === false
    // The last failure, in Korean; cleared by the next choice.
    property string message: ""
    property bool messageForOutput: true

    // Choose a device. Returns false when nothing was asked of PipeWire.
    function select(sink, node) {
        if (!ready || !node || !Number.isInteger(node.id)) return false;
        const list = sink ? outputs : inputs;
        if (!list.some(device => device.id === node.id)) return false;
        const current = sink ? defaultSinkId : defaultSourceId;
        message = "";
        if (current === node.id) { pending = null; verify.stop(); return false; }
        pending = {sink: sink, id: node.id, label: Logic.deviceLabel(node)};
        verify.restart();
        try {
            if (sink) Pipewire.preferredDefaultAudioSink = node;
            else Pipewire.preferredDefaultAudioSource = node;
        } catch (error) {
            fail("기본 장치를 바꾸지 못했습니다: " + pending.label);
            return true;
        }
        check();
        return true;
    }
    function fail(text) {
        messageForOutput = !pending || pending.sink === true;
        message = text;
        pending = null;
        verify.stop();
    }
    function check() {
        if (!pending) return;
        const current = pending.sink ? defaultSinkId : defaultSourceId;
        if (current === pending.id) { pending = null; verify.stop(); return; }
        const list = pending.sink ? outputs : inputs;
        if (!list.some(device => device.id === pending.id))
            fail("장치가 분리되어 바꾸지 못했습니다: " + pending.label);
    }
    onDefaultSinkIdChanged: check()
    onDefaultSourceIdChanged: check()
    onOutputsChanged: check()
    onInputsChanged: check()
    onReadyChanged: if (!ready && pending) fail("PipeWire 연결이 끊겨 장치를 바꾸지 못했습니다.")

    property Timer verify: Timer {
        interval: state.verifyTimeout
        onTriggered: {
            if (!state.pending) return;
            state.fail((state.pending.sink ? "소리 출력이" : "마이크가") + " 바뀌지 않았습니다: "
                       + state.pending.label + ". 장치가 응답하지 않습니다.");
        }
    }

    // App streams and the chosen microphone. A node must be bound before its
    // volume can be read or set; volumes above 100% are left alone until moved.
    function setNodeVolume(node, level) {
        if (!node || node.ready !== true || !node.audio || !Number.isFinite(level)) return false;
        node.audio.volume = Math.max(0, Math.min(100, Math.round(level))) / 100;
        return true;
    }
    function toggleNodeMute(node) {
        if (!node || node.ready !== true || !node.audio) return false;
        node.audio.muted = node.audio.muted !== true;
        return true;
    }

    // Every device candidate is bound, virtual ones included: whether a node is
    // virtual is only known from its bound properties, and dropping it from the
    // tracker after that could unbind it and bring it back in a loop.
    readonly property PwObjectTracker tracker: PwObjectTracker {
        objects: Logic.deviceCandidates(state.nodes).concat(state.streams)
    }
}
