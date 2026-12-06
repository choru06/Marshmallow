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
    // A headset can change both defaults concurrently. Each direction owns
    // its own observation deadline and error, never the other direction's.
    property var outputRequest: null
    property var inputRequest: null
    property string outputMessage: ""
    property string inputMessage: ""
    function pendingFor(sink) { return sink ? outputRequest : inputRequest; }
    function setPending(sink, value) {
        if (sink) outputRequest = value;
        else inputRequest = value;
    }
    function setMessage(sink, value) {
        if (sink) outputMessage = value;
        else inputMessage = value;
    }
    function timerFor(sink) { return sink ? outputVerify : inputVerify; }

    // A no-op click on the observed current device must not abandon an
    // in-flight request. New non-current choices replace only their direction.
    function liveNodes() {
        return Pipewire.ready === true && Pipewire.nodes ? (Pipewire.nodes.values || []) : [];
    }
    function liveDevices(sink) {
        return Logic.hardwareDevices(liveNodes(), sink);
    }
    function observedDefault(sink) {
        return sink ? Pipewire.defaultAudioSink : Pipewire.defaultAudioSource;
    }
    function select(sink, node) {
        if (!ready || !node || !Number.isInteger(node.id)) return false;
        // Numeric IDs may be reused after unplug. Check the live graph, not
        // a row or an ID from an earlier snapshot.
        if (!liveDevices(sink).includes(node)) return false;
        const current = observedDefault(sink);
        const pending = pendingFor(sink);
        if (current === node || (pending && pending.node === node)) return false;
        setMessage(sink, "");
        const request = {id: node.id, node: node, label: Logic.deviceLabel(node)};
        setPending(sink, request);
        timerFor(sink).restart();
        try {
            if (sink) Pipewire.preferredDefaultAudioSink = node;
            else Pipewire.preferredDefaultAudioSource = node;
        } catch (error) {
            fail(sink, "기본 장치를 바꾸지 못했습니다: " + request.label);
            return true;
        }
        check(sink);
        return true;
    }
    function clear(sink) {
        setPending(sink, null);
        timerFor(sink).stop();
    }
    function fail(sink, text) {
        setMessage(sink, text);
        clear(sink);
    }
    function check(sink) {
        const pending = pendingFor(sink);
        if (!pending) return;
        if (!ready) {
            fail(sink, "PipeWire 연결이 끊겨 장치를 바꾸지 못했습니다.");
            return;
        }
        if (!pending.node || !liveDevices(sink).includes(pending.node)) {
            fail(sink, "장치가 분리되어 바꾸지 못했습니다: " + pending.label);
            return;
        }
        if (observedDefault(sink) === pending.node) clear(sink);
    }
    function expired(sink) {
        check(sink);
        const pending = pendingFor(sink);
        if (!pending) return;
        fail(sink, (sink ? "소리 출력이" : "마이크가") + " 바뀌지 않았습니다: "
             + pending.label + ". 장치가 응답하지 않습니다.");
    }
    onDefaultSinkChanged: check(true)
    onDefaultSourceChanged: check(false)
    onOutputsChanged: check(true)
    onInputsChanged: check(false)
    onReadyChanged: if (!ready) { check(true); check(false); }

    property Timer outputVerify: Timer {
        interval: state.verifyTimeout
        onTriggered: state.expired(true)
    }
    property Timer inputVerify: Timer {
        interval: state.verifyTimeout
        onTriggered: state.expired(false)
    }

    // App streams and the chosen microphone. A node must be bound before its
    // volume can be read or set; volumes above 100% are left alone until moved.
    function canWrite(node) {
        if (!node || node.ready !== true || !node.audio) return false;
        const live = liveNodes();
        if (!live.includes(node)) return false;
        if (Logic.playbackStreams(live).includes(node)) return true;
        return !inputRequest && node === observedDefault(false)
            && node.isStream === false && node.isSink === false;
    }
    function setNodeVolume(node, level) {
        if (!canWrite(node) || !Number.isFinite(level)) return false;
        node.audio.volume = Math.max(0, Math.min(100, Math.round(level))) / 100;
        return true;
    }
    function toggleNodeMute(node) {
        if (!canWrite(node)) return false;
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
