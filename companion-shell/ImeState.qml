// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "ImeLookupLogic.js" as Lookup

Scope {
    id: ime
    property bool requested: false
    property bool ready: false
    readonly property bool stopping: !requested && worker.running
    // Reserve the transition without emitting a QML property notification.
    // A disable during publication is irrevocable for this launch.
    readonly property var lifecycleGate: ({transition:null})
    property var state: null
    property string message: ""
    property bool showStatus: false
    property double lastLabelRevision: 0
    property var lookupSession: ({})
    property double consumedRevision: -1
    readonly property bool lookupActionable: ready && requested && worker.running && hasLookup
        && consumedRevision !== state.revision
    readonly property bool hasLookup: !!state && state.lookup && state.rows.length > 0
    readonly property bool hasText: !!state && ((state.auxVisible && !!state.aux) || (state.preeditVisible && !!state.preedit))
    readonly property bool showPanel: ready && (hasLookup || hasText || showStatus)
    function reset() {
        ready = false;
        lookupSession = ({});
        consumedRevision = -1;
        state = null;
        showStatus = false;
        lastLabelRevision = 0;
        statusDeadline.stop();
    }
    function stopWorker() {
        if (worker.running) {
            worker.signal(15);
            if (worker.running && !stopDeadline.running) stopDeadline.restart();
        }
    }
    function retireSession() {
        requested = false;
        launchDeadline.stop();
        reset();
    }
    function setEnabled(wanted) {
        if (lifecycleGate.transition) {
            if (!wanted) lifecycleGate.transition.retired = true;
            return false;
        }
        if (wanted && (requested || worker.running)) return false;
        const transition = {retired:!wanted};
        lifecycleGate.transition = transition;
        try {
            if (wanted) {
                reset();
                if (!transition.retired) requested = true;
                if (!transition.retired) message = "입력기 연결 중…";
                if (!transition.retired) launchDeadline.restart();
                if (!transition.retired) worker.running = true;
                if (!transition.retired) return true;
            }
            retireSession();
            message = "";
            stopWorker();
            return false;
        } finally {
            lifecycleGate.transition = null;
        }
    }
    function workerExited() {
        const prior = lifecycleGate.transition;
        if (prior) prior.retired = true;
        else lifecycleGate.transition = {retired:true};
        try {
            stopDeadline.stop();
            if (requested) message = message || "입력기 연결이 종료되었습니다. 기본 입력 패널로 돌아갑니다.";
            retireSession();
        } finally {
            lifecycleGate.transition = prior;
        }
    }
    function accept(value) {
        if (!requested || !worker.running || !value || typeof value !== "object") return;
        const session = lookupSession;
        if (value.ready === true) {
            if (ready) return;
            ready = true;
            if (!requested || lookupSession !== session) return;
            message = "";
            if (!requested || lookupSession !== session) return;
            launchDeadline.stop();
            return;
        }
        if (value.error) {
            message = "기존 입력 패널이 있거나 Fcitx5/Kimpanel을 사용할 수 없습니다.";
            return;
        }
        const next = value.state;
        if (!ready || !next || !Array.isArray(next.rows) || next.rows.length > 32
                || !Array.isArray(next.rect) || next.rect.length !== 4 || !next.rect.every(Number.isFinite)
                || next.rect[2] < 0 || next.rect[3] < 0
                || !Number.isSafeInteger(next.revision) || next.revision < 0
                || !Number.isSafeInteger(next.labelRevision) || next.labelRevision < 0
                || typeof next.label !== "string" || typeof next.aux !== "string" || typeof next.preedit !== "string"
                || next.label.length > 24 || next.aux.length > 256 || next.preedit.length > 256
                || typeof next.lookup !== "boolean" || typeof next.previous !== "boolean" || typeof next.following !== "boolean"
                || typeof next.auxVisible !== "boolean" || typeof next.preeditVisible !== "boolean" || !Number.isInteger(next.cursor)
                || !next.rows.every(row => row && Number.isInteger(row.index) && row.index >= 0 && row.index < 32
                    && typeof row.label === "string" && row.label.length <= 20 && typeof row.text === "string" && row.text.length <= 256)) return;
        if (!Lookup.uniqueIndices(next.rows) || (state && (next.revision < state.revision
                || next.labelRevision < state.labelRevision))) return;
        if (state && next.revision === state.revision) {
            // Same revision may move the caret or cursor, not change candidates.
            // Keep the original array so Repeater preserves the pressed delegate.
            if (!Lookup.sameTable(state,next) || (state.lookup && !next.lookup)) return;
            state = Object.assign({},next,{rows:state.rows});
        } else state = next;
        if (!requested || lookupSession !== session || !state || state.revision !== next.revision
                || state.labelRevision !== next.labelRevision) return;
        const newLabel = next.labelRevision > lastLabelRevision && next.label;
        lastLabelRevision = next.labelRevision;
        if (!requested || lookupSession !== session || !state || state.labelRevision !== next.labelRevision) return;
        if (newLabel) {
            showStatus = true;
            if (requested && lookupSession === session && state && state.labelRevision === next.labelRevision)
                statusDeadline.restart();
        }
    }
    function send(action, index, expectedRevision, expectedSession) {
        if (!lookupActionable || expectedSession !== lookupSession || expectedRevision !== state.revision
                || !["select", "prev", "next"].includes(action)) return false;
        if (action === "select" && !state.rows.some(row => row.index === index && row.label)) return false;
        if (action === "prev" && !state.previous || action === "next" && !state.following) return false;
        // One local command per observed lookup, before the bridge acknowledgement.
        consumedRevision = expectedRevision;
        if (!requested || !ready || !worker.running || expectedSession !== lookupSession
                || !state || state.revision !== expectedRevision) return false;
        worker.write(JSON.stringify({action: action, index: index, revision: expectedRevision}) + "\n");
        return true;
    }
    Process {
        id: worker
        objectName: "imeWorker"
        readonly property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
        command: daemon ? [daemon, "--kimpanel"] : ["python3", "-B", Quickshell.shellPath("kimpanel_bridge.py")]
        stdinEnabled: true
        stdout: SplitParser {
            onRead: line => {
                try { ime.accept(JSON.parse(line)); } catch (_) {}
            }
        }
        // A start acknowledgement can arrive after a cancellation.
        onStarted: if (!ime.requested) ime.stopWorker()
        onExited: ime.workerExited()
    }
    Timer {
        id: launchDeadline
        interval: 7000
        onTriggered: if (!ime.ready) {
            ime.setEnabled(false);
            ime.message = "입력기 응답이 없어 기본 입력 패널을 유지합니다.";
        }
    }
    Timer {
        id: stopDeadline
        objectName: "imeStopDeadline"
        interval: 1000
        onTriggered: if (!ime.requested && worker.running) worker.signal(9)
    }
    Timer {
        id: statusDeadline
        interval: 1200
        onTriggered: ime.showStatus = false
    }
}
