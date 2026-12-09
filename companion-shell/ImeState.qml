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
    function setEnabled(wanted) {
        if (wanted && worker.running) return;
        requested = wanted;
        reset();
        if (wanted) {
            message = "입력기 연결 중…";
            worker.running = true;
            launchDeadline.restart();
        } else {
            launchDeadline.stop();
            message = "";
            if (worker.running) worker.signal(15);
        }
    }
    function accept(value) {
        if (!requested || !value || typeof value !== "object") return;
        if (value.ready === true) {
            ready = true;
            message = "";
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
        if (next.labelRevision > lastLabelRevision && next.label) {
            showStatus = true;
            statusDeadline.restart();
        }
        lastLabelRevision = next.labelRevision;
    }
    function send(action, index, expectedRevision, expectedSession) {
        if (!lookupActionable || expectedSession !== lookupSession || expectedRevision !== state.revision
                || !["select", "prev", "next"].includes(action)) return false;
        if (action === "select" && !state.rows.some(row => row.index === index && row.label)) return false;
        if (action === "prev" && !state.previous || action === "next" && !state.following) return false;
        // One local command per observed lookup, before the bridge acknowledgement.
        consumedRevision = expectedRevision;
        if (!ready || !worker.running || expectedSession !== lookupSession
                || !state || state.revision !== expectedRevision) return false;
        worker.write(JSON.stringify({action: action, index: index, revision: expectedRevision}) + "\n");
        return true;
    }
    Process {
        id: worker
        objectName: "imeWorker"
        command: ["python3", "-B", Quickshell.shellPath("kimpanel_bridge.py")]
        stdinEnabled: true
        stdout: SplitParser {
            onRead: line => {
                try { ime.accept(JSON.parse(line)); } catch (_) {}
            }
        }
        onExited: {
            launchDeadline.stop();
            if (ime.requested) ime.message = ime.message || "입력기 연결이 종료되었습니다. 기본 입력 패널로 돌아갑니다.";
            ime.requested = false;
            ime.reset();
        }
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
        id: statusDeadline
        interval: 1200
        onTriggered: ime.showStatus = false
    }
}
