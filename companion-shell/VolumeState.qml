import QtQml
import Quickshell.Services.Pipewire

// Follows the default output so the island can show a change made with the hardware keys.
QtObject {
    id: state
    // Optional snapshot from the bridge when live PipeWire data is unavailable.
    property var snapshot: null
    readonly property var sink: Pipewire.defaultAudioSink
    readonly property var source: Pipewire.defaultAudioSource
    readonly property bool sinkReady: !!sink && sink.ready === true && !!sink.audio
    readonly property bool sourceReady: !!source && source.ready === true && !!source.audio
    readonly property var fallbackSound: snapshot && snapshot.sound ? snapshot.sound : null
    readonly property bool ready: sinkReady || (fallbackSound !== null && Number.isFinite(fallbackSound.value))
    readonly property int percent: sinkReady ? Math.round(sink.audio.volume * 100) : ready ? fallbackSound.value : -1
    readonly property bool muted: sinkReady ? sink.audio.muted === true : ready && fallbackSound.muted === true
    readonly property var outputNodes: {
        if (!Pipewire.ready) return [];
        const outputs = [];
        const nodes = (Pipewire.nodes && Pipewire.nodes.values) || [];
        for (let i = 0; i < nodes.length; ++i) {
            const node = nodes[i];
            if (node && node.isSink && !node.isStream && node.audio) outputs.push(node);
        }
        return outputs;
    }
    readonly property var outputs: Pipewire.ready ? outputNodes.map(node => ({
        id: node.id, name: node.description || node.nickname || node.name
    })) : snapshot && Array.isArray(snapshot.sinks) ? snapshot.sinks : []
    readonly property var defaultSink: sink ? sink.id : snapshot && snapshot.defaultSink !== undefined
                                                         ? snapshot.defaultSink : null
    // The quick output picker carries a generation and index across QVariant
    // conversion, then resolves the original live object at activation.
    readonly property bool outputChoicesAvailable: Pipewire.ready === true
    property int outputChoiceRevision: 0
    onOutputNodesChanged: { outputChoiceRevision++; observeOutputSelection(); }
    readonly property var outputChoiceRows: outputNodes.map((node,index) => ({
        native:true, id:node.id, name:node.description || node.nickname || node.name,
        index:index, revision:outputChoiceRevision
    }))
    property bool outputSelectionBusy: false
    property var pendingSink: null
    property string outputSelectionMessage: ""
    readonly property Timer outputSelectionDeadline: Timer {
        interval: 5000
        onTriggered: state.expireOutputSelection()
    }
    onSinkChanged: observeOutputSelection()
    onOutputChoicesAvailableChanged: observeOutputSelection()

    function outputChoiceNode(row) {
        if (!outputChoicesAvailable || !row || row.native !== true || row.revision !== outputChoiceRevision
                || !Number.isInteger(row.index) || row.index < 0 || row.index >= outputNodes.length) return null;
        const node = outputNodes[row.index];
        return node && node.id === row.id ? node : null;
    }
    function selectSinkChoice(row) {
        if (outputSelectionBusy) return false;
        const node = outputChoiceNode(row);
        if (!node) {
            outputSelectionMessage = "출력 장치가 변경되었습니다. 다시 선택하세요.";
            return false;
        }
        return selectOutputNode(node);
    }
    function finishOutputSelection(message) {
        outputSelectionDeadline.stop();
        pendingSink = null;
        outputSelectionMessage = message;
        outputSelectionBusy = false;
    }
    function observeOutputSelection() {
        if (!outputSelectionBusy) return;
        if (!pendingSink || !Pipewire.ready || !outputNodes.includes(pendingSink))
            finishOutputSelection("출력 장치가 사라졌습니다. 다시 선택하세요.");
        else if (sink === pendingSink)
            finishOutputSelection("");
    }
    function expireOutputSelection() {
        observeOutputSelection();
        if (outputSelectionBusy)
            finishOutputSelection("출력 전환을 확인하지 못했습니다. 다시 선택하세요.");
    }
    function selectOutputNode(node) {
        if (outputSelectionBusy) return false;
        if (!node || !Pipewire.ready || !outputNodes.includes(node)) {
            outputSelectionMessage = "출력 장치가 변경되었습니다. 다시 선택하세요.";
            return false;
        }
        if (sink === node) { outputSelectionMessage = ""; return true; }
        pendingSink = node;
        outputSelectionBusy = true;
        outputSelectionMessage = "출력 전환 중…";
        outputSelectionDeadline.restart();
        try { Pipewire.preferredDefaultAudioSink = node; }
        catch (_) {
            finishOutputSelection("출력 전환에 실패했습니다. 다시 선택하세요.");
            return false;
        }
        observeOutputSelection();
        return true;
    }
    // Only non-stream audio sources are candidates. Keep their live object
    // identity: PipeWire may reuse a numeric id after a device is unplugged.
    readonly property var sourceNodes: {
        if (!Pipewire.ready) return [];
        const nodes = (Pipewire.nodes && Pipewire.nodes.values) || [];
        return Array.from(nodes).filter(node => node && node.isSink === false
            && node.isStream === false && !!node.audio);
    }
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
    onSourceChanged: observeSourceSelection()
    onSourceNodesChanged: observeSourceSelection()

    function finishSourceSelection(message) {
        sourceSelectionDeadline.stop();
        pendingSource = null;
        sourceSelectionBusy = false;
        sourceSelectionMessage = message;
    }
    function observeSourceSelection() {
        if (!sourceSelectionBusy) return;
        if (!pendingSource || !Pipewire.ready || !sourceNodes.includes(pendingSource)) {
            finishSourceSelection("입력 장치가 사라졌어요. 다시 선택하세요.");
        } else if (source === pendingSource) {
            finishSourceSelection("");
        }
    }
    function selectSource(node) {
        if (sourceSelectionBusy) return false;
        if (!node || !Pipewire.ready || !sourceNodes.includes(node)) {
            sourceSelectionMessage = "입력 장치를 다시 선택하세요.";
            return false;
        }
        if (source === node) {
            sourceSelectionMessage = "";
            return true;
        }
        pendingSource = node;
        sourceSelectionBusy = true;
        sourceSelectionMessage = "입력 전환 중…";
        sourceSelectionDeadline.restart();
        // This writes only a preference. The actual default is observed
        // independently; it may remain unchanged or briefly become null.
        try {
            Pipewire.preferredDefaultAudioSource = node;
        } catch (_) {
            finishSourceSelection("입력 전환에 실패했어요. 다시 선택하세요.");
            return false;
        }
        observeSourceSelection();
        return true;
    }
    readonly property bool micAvailable: sourceReady || !!(snapshot && snapshot.mic && snapshot.mic.available)
    readonly property bool micMuted: sourceReady ? source.audio.muted === true
        : !!(snapshot && snapshot.mic && snapshot.mic.available && snapshot.mic.muted)
    readonly property int micPercent: {
        const level = sourceReady ? source.audio.volume * 100
            : snapshot && snapshot.mic && snapshot.mic.available ? snapshot.mic.value : -1;
        return Number.isFinite(level) && level >= 0 ? Math.round(level) : -1;
    }

    // Native audio writes. Return expected state, not a server acknowledgement.
    // The expected node is a live object reference, not a serialized device ID:
    // a hot-unplug can recycle the ID before the confirmation timer runs.
    function requestSound(verb, argument) {
        if (verb === "mic-volume") {
            if (!sourceReady || micPercent < 0 || !/^[0-9]{1,3}$/.test(String(argument)) || Number(argument) > 100)
                return null;
            const node = source;
            const level = Number(argument);
            node.audio.volume = level / 100;
            return {source: true, node: node, id: node.id, level: level};
        }
        if (!sinkReady || outputSelectionBusy) return null;
        const node = sink;
        let level = Math.round(node.audio.volume * 100);
        let mute = node.audio.muted === true;
        if (verb === "volume" && /^[0-9]{1,3}$/.test(String(argument)) && Number(argument) <= 100)
            level = Number(argument);
        else if (verb === "sound" && argument === "up") level = Math.min(100, level + 5);
        else if (verb === "sound" && argument === "down") level = Math.max(0, Math.min(100, level - 5));
        else if (verb === "sound" && argument === "mute") mute = !mute;
        else return null;
        if (verb === "sound" && argument === "mute") node.audio.muted = mute;
        else node.audio.volume = level / 100;
        return {node:node, id:node.id, level:level, muted:mute};
    }
    function soundObservation(expected) {
        if (expected && expected.source === true) {
            if (!sourceReady || source !== expected.node || source.id !== expected.id || micPercent < 0) return null;
            return {matches: Math.abs(micPercent - expected.level) <= 1,
                value: {mic: {available: true, value: micPercent, muted: micMuted}}};
        }
        if (!sinkReady || !expected || sink !== expected.node || sink.id !== expected.id) return null;
        const current = {value:Math.round(sink.audio.volume * 100),muted:sink.audio.muted === true};
        return {matches:current.value === expected.level && current.muted === expected.muted,value:{sound:current}};
    }

    function selectSink(id) {
        const node = outputNodes.find(output => output.id === id);
        return selectOutputNode(node);
    }
    function setMicMuted(mute) {
        if (!sourceReady || typeof mute !== "boolean") return false;
        source.audio.muted = mute;
        return true;
    }
    function toggleMic() { return setMicMuted(!micMuted); }

    property PwObjectTracker tracker: PwObjectTracker {
        objects: [state.sink, state.source].filter(node => !!node)
    }
}
