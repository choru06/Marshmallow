// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "ActionQueue.js" as ActionQueue

// One capability discovery queue per shell, independent of output lifetime.
Scope {
    id: monitor
    required property bool standaloneMode
    property var state: ActionQueue.capabilities({}, null, standaloneMode)
    // BridgeProcess clears running before it emits finished. Keep our
    // logical request reserved until the capability result has been consumed.
    property bool probePending: false
    readonly property var probeGate: ({phase:"idle"})
    readonly property bool running: probePending || request.running
    property int attempts: 0
    property bool refreshQueued: false
    readonly property var backoff: [2000, 4000, 8000, 15000, 30000, 60000]

    function probe(allowCompleted) {
        if (probeGate.phase !== "idle" || running || (state.complete && !allowCompleted)) return false;
        probeGate.phase = "launching";
        probePending = true;
        retry.stop();
        if (state.complete || allowCompleted) attempts = 0;
        attempts++;
        probeGate.phase = "pending";
        if (!request.start(["python3", Quickshell.shellPath("bridge.py"), "capabilities"])) {
            accept({ok: false});
            return false;
        }
        return true;
    }

    // A user explicitly asking to check again must receive a fresh probe.
    // Concurrent explicit requests coalesce into at most one follow-up.
    function refresh() {
        if (probeGate.phase !== "idle" || running) {
            refreshQueued = true;
            return;
        }
        probe(true);
    }

    function accept(result) {
        if (probeGate.phase !== "pending") return;
        probeGate.phase = "finishing";
        let follow = false;
        try {
            state = ActionQueue.capabilities(state, result, standaloneMode);
            if (!refreshQueued && !state.complete && attempts > 0 && attempts <= backoff.length) {
                retry.interval = backoff[attempts - 1];
                retry.restart();
            }
            // Synchronous running/state/timer observers may request a new
            // probe. Keep the terminal gate until all old writes are complete.
            probePending = false;
            if (refreshQueued) {
                follow = true;
                refreshQueued = false;
            }
        } finally {
            probeGate.phase = "idle";
        }
        if (follow) probe(true);
    }

    // Require successful exit and valid JSON before advertising capabilities.
    // BridgeProcess already handles stdout/exit ordering, failed start, timeout.
    BridgeProcess {
        id: request
        objectName: "capabilityRequest"
        onFinished: result => monitor.accept(result)
    }
    Timer {
        id: retry
        objectName: "capabilityRetry"
        onTriggered: monitor.probe(false)
    }
    Component.onCompleted: probe(false)
}
