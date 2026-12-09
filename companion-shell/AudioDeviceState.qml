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
    // Non-notifying per-direction transaction owner. The other direction
    // remains independently selectable during publication and retirement.
    readonly property var selectionGate: ({output:null,input:null})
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
        return Pipewire.ready && Pipewire.nodes ? Pipewire.nodes.values || [] : [];
    }
    function observedDefault(sink) {
        return sink ? Pipewire.defaultAudioSink : Pipewire.defaultAudioSource;
    }
    function gateKey(sink) { return sink ? "output" : "input"; }
    function liveRequest(sink, request) {
        return Pipewire.ready && Logic.liveNode(Logic.hardwareDevices(liveNodes(), sink), request.node);
    }
    function select(sink, node) {
        const key = gateKey(sink);
        if (selectionGate[key] || !Pipewire.ready || !node || !Number.isInteger(node.id)) return false;
        const request = {id: node.id, node: node, label: Logic.deviceLabel(node)};
        if (!liveRequest(sink, request)) return false;
        const current = observedDefault(sink), pending = pendingFor(sink);
        if (current === node || (pending && pending.node === node)) return false;
        const attempt = {request:request, retired:false};
        selectionGate[key] = attempt;
        try {
            timerFor(sink).stop();
            setPending(sink, request);
            setMessage(sink, "");
            // A notification can remove and re-add the same node while
            // publishing pending/message. Once retired, never write it.
            if (attempt.retired || !liveRequest(sink, request)) {
                finish(sink, request, "장치가 분리되어 바꾸지 못했습니다: " + request.label);
                return false;
            }
            if (observedDefault(sink) !== node) {
                try {
                    if (sink) Pipewire.preferredDefaultAudioSink = node;
                    else Pipewire.preferredDefaultAudioSource = node;
                } catch (_) {
                    finish(sink, request, "기본 장치를 바꾸지 못했습니다: " + request.label);
                    return true;
                }
            }
            if (attempt.retired || !liveRequest(sink, request)) {
                finish(sink, request, "장치가 분리되어 바꾸지 못했습니다: " + request.label);
                return true;
            }
            if (observedDefault(sink) === node) finish(sink, request, "");
            else timerFor(sink).restart();
            return true;
        } finally {
            selectionGate[key] = null;
            if (pendingFor(sink) === request) {
                if (attempt.retired) finish(sink, request, "장치가 분리되어 바꾸지 못했습니다: " + request.label);
                else check(sink);
            }
        }
    }
    function finish(sink, request, text) {
        const key = gateKey(sink), prior = selectionGate[key];
        if (pendingFor(sink) !== request) return;
        if (!prior) selectionGate[key] = {request:request,retired:true};
        try {
            timerFor(sink).stop();
            if (text !== undefined) setMessage(sink, text);
            setPending(sink, null);
        } finally {
            if (!prior) selectionGate[key] = null;
        }
    }
    function clear(sink) {
        const attempt = selectionGate[gateKey(sink)];
        if (attempt) { attempt.retired = true; return; }
        finish(sink, pendingFor(sink));
    }
    function fail(sink, text) {
        const attempt = selectionGate[gateKey(sink)];
        if (attempt) { attempt.retired = true; return; }
        finish(sink, pendingFor(sink), text);
    }
    function check(sink) {
        const attempt = selectionGate[gateKey(sink)];
        if (attempt) {
            if (!liveRequest(sink, attempt.request)) attempt.retired = true;
            return;
        }
        const pending = pendingFor(sink);
        if (!pending) return;
        if (!Pipewire.ready) {
            finish(sink, pending, "PipeWire 연결이 끊겨 장치를 바꾸지 못했습니다.");
            return;
        }
        if (!liveRequest(sink, pending)) {
            finish(sink, pending, "장치가 분리되어 바꾸지 못했습니다: " + pending.label);
            return;
        }
        if (observedDefault(sink) === pending.node) finish(sink, pending, "");
    }
    function expired(sink) {
        if (selectionGate[gateKey(sink)]) return;
        const pending = pendingFor(sink);
        check(sink);
        if (!pending || pendingFor(sink) !== pending) return;
        finish(sink, pending, (sink ? "소리 출력이" : "마이크가") + " 바뀌지 않았습니다: "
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
    function canAdjustNode(node) {
        const source = observedDefault(false);
        return !(inputRequest && node === source)
            && Logic.adjustableNode(Pipewire.ready, liveNodes(), source, node);
    }
    function setNodeVolume(node, level) {
        if (!canAdjustNode(node) || !Number.isFinite(level)) return false;
        node.audio.volume = Math.max(0, Math.min(100, Math.round(level))) / 100;
        return true;
    }
    function toggleNodeMute(node) {
        if (!canAdjustNode(node)) return false;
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
