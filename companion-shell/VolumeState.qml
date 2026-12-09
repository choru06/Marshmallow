import QtQml
import Quickshell.Services.Pipewire
import "AudioDeviceLogic.js" as Logic

// Follows the default output so the island can show a change made with the hardware keys.
QtObject {
    id: state
    // Optional snapshot from the bridge when live PipeWire data is unavailable.
    property var snapshot: null
    readonly property var sink: Pipewire.ready === true ? Pipewire.defaultAudioSink : null
    readonly property var source: Pipewire.ready === true ? Pipewire.defaultAudioSource : null
    readonly property bool sinkReady: !!sink && sink.ready === true && !!sink.audio && outputNodes.includes(sink)
    readonly property bool sourceReady: !!source && source.ready === true && !!source.audio && sourceNodes.includes(source)
    // A confirmation belongs to a continuous default-device lifetime.
    property double sinkEpoch: 0
    property double sourceEpoch: 0
    onSinkReadyChanged: sinkEpoch++
    onSourceReadyChanged: sourceEpoch++
    onSinkSelectionBusyChanged: if (sinkSelectionBusy) sinkEpoch++
    onSourceSelectionBusyChanged: if (sourceSelectionBusy) sourceEpoch++
    readonly property var fallbackSound: snapshot && snapshot.sound ? snapshot.sound : null
    // An unknown gain on the live device is not zero, nor a reading from
    // a different device. Device authority and numeric readiness are separate.
    readonly property int percent: sinkReady ? Logic.percent(sink) : Logic.percentValue(fallbackSound ? fallbackSound.value : -1)
    readonly property bool ready: percent >= 0
    readonly property bool muted: sinkReady ? sink.audio.muted === true : ready && fallbackSound.muted === true
    readonly property var outputNodes: {
        const outputs = [];
        if (!Pipewire.ready) return outputs;
        const nodes = (Pipewire.nodes && Pipewire.nodes.values) || [];
        for (let i = 0; i < nodes.length; ++i) {
            const node = nodes[i];
            if (node && node.isSink && !node.isStream && node.audio) outputs.push(node);
        }
        return outputs;
    }
    readonly property bool outputSelectionAvailable: Pipewire.ready === true
    readonly property var outputs: outputSelectionAvailable ? outputNodes.map(node => ({
        id: node.id, name: node.description || node.nickname || node.name
    })) : snapshot && Array.isArray(snapshot.sinks) ? snapshot.sinks : []
    readonly property var defaultSink: sink && outputNodes.includes(sink) ? sink.id : outputSelectionAvailable ? null : snapshot && snapshot.defaultSink !== undefined
                                                         ? snapshot.defaultSink : null
    // Only non-stream audio sources are candidates. Keep their live object
    // identity: PipeWire may reuse a numeric id after a device is unplugged.
    readonly property var sourceNodes: {
        if (!Pipewire.ready) return [];
        const nodes = (Pipewire.nodes && Pipewire.nodes.values) || [];
        return Array.from(nodes).filter(node => node && node.isSink === false
            && node.isStream === false && !!node.audio);
    }
    // The attempt owns the exact live object even before pending/busy
    // properties are published. Loss is irreversible for this request.
    readonly property var selectionGate: ({source:null,sink:null})
    property bool sourceSelectionBusy: false
    property var pendingSource: null
    property string sourceSelectionMessage: ""
    readonly property Timer sourceSelectionDeadline: Timer {
        interval: 5000
        onTriggered: {
            state.observeSourceSelection();
            if (state.sourceSelectionBusy)
                state.finishSourceSelection("입력 전환을 확인하지 못했어요.");
        }
    }
    onSourceChanged: { sourceEpoch++; observeSourceSelection(); }
    onSourceNodesChanged: observeSourceSelection()
    property Connections sourceProviderConnection: Connections {
        target: Pipewire
        function onReadyChanged() { state.observeSourceSelection(); }
    }

    function sourceSelectionLive(node) {
        return !!node && Pipewire.ready && sourceNodes.includes(node);
    }
    function finishSourceSelection(message) {
        const attempt = selectionGate.source;
        if (attempt && attempt.finishing) return;
        if (attempt) attempt.finishing = true;
        sourceSelectionDeadline.stop();
        pendingSource = null;
        sourceSelectionMessage = message;
        sourceSelectionBusy = false;
        selectionGate.source = null;
    }
    function observeSourceSelection() {
        const attempt = selectionGate.source;
        if (!attempt || attempt.finishing) return;
        if (!sourceSelectionLive(attempt.node)) attempt.retired = true;
        if (attempt.launching) return;
        if (attempt.retired) {
            finishSourceSelection("입력 장치가 사라졌어요. 다시 선택하세요.");
        } else if (source === attempt.node) {
            finishSourceSelection("");
        }
    }
    function selectSource(node) {
        if (sourceSelectionBusy || selectionGate.source) return false;
        if (!sourceSelectionLive(node)) {
            sourceSelectionMessage = "입력 장치를 다시 선택하세요.";
            return false;
        }
        if (source === node) {
            sourceSelectionMessage = "";
            return true;
        }
        const attempt = {node:node, retired:false, launching:true, finishing:false};
        selectionGate.source = attempt;
        pendingSource = node;
        sourceSelectionBusy = true;
        sourceSelectionMessage = "입력 전환 중…";
        // Property notifications can synchronously remove or replace a node.
        // Never write a preference for an object observed to be retired.
        if (attempt.retired || !sourceSelectionLive(node)) {
            finishSourceSelection("입력 장치가 사라졌어요. 다시 선택하세요.");
            return false;
        }
        if (source !== node) {
            try {
                Pipewire.preferredDefaultAudioSource = node;
            } catch (_) {
                finishSourceSelection("입력 전환에 실패했어요. 다시 선택하세요.");
                return false;
            }
        }
        attempt.launching = false;
        if (attempt.retired || !sourceSelectionLive(node)) {
            finishSourceSelection("입력 장치가 사라졌어요. 다시 선택하세요.");
            return false;
        }
        if (source === node) {
            finishSourceSelection("");
        } else {
            sourceSelectionDeadline.restart();
        }
        return true;
    }

    readonly property bool micAvailable: sourceReady || !!(snapshot && snapshot.mic && snapshot.mic.available)
    readonly property bool micMuted: sourceReady ? source.audio.muted === true
        : !!(snapshot && snapshot.mic && snapshot.mic.available && snapshot.mic.muted)
    readonly property int micPercent: {
        return sourceReady ? Logic.percent(source)
            : Logic.percentValue(snapshot && snapshot.mic && snapshot.mic.available ? snapshot.mic.value : -1);
    }

    // Native audio writes. Return expected state, not a server acknowledgement.
    // The expected node is a live object reference, not a serialized device ID:
    // a hot-unplug can recycle the ID before the confirmation timer runs.
    function requestSound(verb, argument) {
        if (verb === "mic-volume") {
            if (!sourceReady || sourceSelectionBusy || selectionGate.source || micPercent < 0 || !/^[0-9]{1,3}$/.test(String(argument)) || Number(argument) > 100)
                return null;
            const node = source;
            const level = Number(argument);
            const expected = {source:true, node:node, id:node.id, level:level, epoch:sourceEpoch};
            node.audio.volume = level / 100;
            return expected;
        }
        if (!sinkReady || sinkSelectionBusy || selectionGate.sink) return null;
        const node = sink;
        let level = Logic.percent(node);
        let mute = node.audio.muted === true;
        const muteOnly = verb === "sound" && argument === "mute";
        if (verb === "sound" && !muteOnly && level < 0) return null;
        if (verb === "volume" && /^[0-9]{1,3}$/.test(String(argument)) && Number(argument) <= 100)
            level = Number(argument);
        else if (verb === "sound" && argument === "up") level = Math.min(100, level + 5);
        else if (verb === "sound" && argument === "down") level = Math.max(0, Math.min(100, level - 5));
        else if (verb === "sound" && argument === "mute") mute = !mute;
        else return null;
        const expected = {node:node, id:node.id, level:level, muted:mute, muteOnly:muteOnly, epoch:sinkEpoch};
        if (muteOnly) node.audio.muted = mute;
        else node.audio.volume = level / 100;
        return expected;
    }
    function soundObservation(expected) {
        if (expected && expected.source === true) {
            if (!sourceReady || sourceSelectionBusy || selectionGate.source || sourceEpoch !== expected.epoch || source !== expected.node || source.id !== expected.id || micPercent < 0) return null;
            return {matches: Math.abs(micPercent - expected.level) <= 1,
                value: {mic: {available: true, value: micPercent, muted: micMuted}}};
        }
        if (!sinkReady || sinkSelectionBusy || selectionGate.sink || !expected || sinkEpoch !== expected.epoch || sink !== expected.node || sink.id !== expected.id) return null;
        const level = Logic.percent(sink);
        const muted = sink.audio.muted === true;
        // Confirm only the property the user changed. An unknown gain can
        // never confirm a level or leak an invalid numeric snapshot. Mute
        // is independently observable even while gain is temporarily unknown.
        return {matches:expected.muteOnly === true ? muted === expected.muted
            : level >= 0 && level === expected.level,
            value:{sound:level >= 0 ? {value:level,muted:muted} : null}};
    }

    property bool sinkSelectionBusy: false
    property var pendingSink: null
    property string sinkSelectionMessage: ""
    readonly property Timer sinkSelectionDeadline: Timer {
        interval: 5000
        onTriggered: {
            state.observeSinkSelection();
            if (state.sinkSelectionBusy)
                state.finishSinkSelection("출력 전환을 확인하지 못했어요. 다시 선택하세요.");
        }
    }
    onSinkChanged: { sinkEpoch++; observeSinkSelection(); }
    onOutputNodesChanged: observeSinkSelection()
    onOutputSelectionAvailableChanged: observeSinkSelection()

    function sinkSelectionLive(node) {
        return !!node && outputSelectionAvailable && outputNodes.includes(node);
    }
    function finishSinkSelection(message) {
        const attempt = selectionGate.sink;
        if (attempt && attempt.finishing) return;
        if (attempt) attempt.finishing = true;
        sinkSelectionDeadline.stop();
        pendingSink = null;
        sinkSelectionMessage = message;
        sinkSelectionBusy = false;
        selectionGate.sink = null;
    }
    function observeSinkSelection() {
        const attempt = selectionGate.sink;
        if (!attempt || attempt.finishing) return;
        if (!sinkSelectionLive(attempt.node)) attempt.retired = true;
        if (attempt.launching) return;
        if (attempt.retired) {
            finishSinkSelection("출력 장치가 사라졌어요. 다시 선택하세요.");
        } else if (sink === attempt.node) {
            finishSinkSelection("");
        }
    }
    function selectSink(id) {
        return selectOutputNode(outputNodes.find(output => output.id === id));
    }
    function selectOutputNode(node) {
        if (sinkSelectionBusy || selectionGate.sink) return false;
        if (!sinkSelectionLive(node)) {
            sinkSelectionMessage = "출력 장치를 다시 선택하세요.";
            return false;
        }
        if (sink === node) {
            sinkSelectionMessage = "";
            return true;
        }
        const attempt = {node:node, retired:false, launching:true, finishing:false};
        selectionGate.sink = attempt;
        pendingSink = node;
        sinkSelectionBusy = true;
        sinkSelectionMessage = "출력 전환 중…";
        // Property notifications can synchronously remove or replace a node.
        // Never write a preference for an object observed to be retired.
        if (attempt.retired || !sinkSelectionLive(node)) {
            finishSinkSelection("출력 장치가 사라졌어요. 다시 선택하세요.");
            return false;
        }
        if (sink !== node) {
            try {
                Pipewire.preferredDefaultAudioSink = node;
            } catch (_) {
                finishSinkSelection("출력 전환에 실패했어요. 다시 선택하세요.");
                return false;
            }
        }
        attempt.launching = false;
        if (attempt.retired || !sinkSelectionLive(node)) {
            finishSinkSelection("출력 장치가 사라졌어요. 다시 선택하세요.");
            return false;
        }
        if (sink === node) {
            finishSinkSelection("");
        } else {
            sinkSelectionDeadline.restart();
        }
        return true;
    }

    function setMicMuted(mute) {
        if (!sourceReady || sourceSelectionBusy || selectionGate.source || typeof mute !== "boolean") return false;
        source.audio.muted = mute;
        return true;
    }
    function toggleMic() { return setMicMuted(!micMuted); }

    property PwObjectTracker tracker: PwObjectTracker {
        objects: [state.sink, state.source].filter(node => !!node)
    }
}
