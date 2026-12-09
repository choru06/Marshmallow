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
    readonly property bool running: request.running
    property int attempts: 0
    property bool refreshQueued: false
    readonly property var backoff: [2000, 4000, 8000, 15000, 30000, 60000]

    function probe(allowCompleted) {
        if (running || (state.complete && !allowCompleted)) return false;
        retry.stop();
        if (state.complete) attempts = 0;
        attempts++;
        if (!request.start(["python3", Quickshell.shellPath("bridge.py"), "capabilities"])) {
            accept({ok: false});
            return false;
        }
        return true;
    }

    // A user explicitly asking to check again must receive a fresh probe.
    // Concurrent explicit requests coalesce into at most one follow-up.
    function refresh() {
        retry.stop();
        attempts = 0;
        if (running) {
            refreshQueued = true;
            return;
        }
        probe(true);
    }

    function accept(result) {
        state = ActionQueue.capabilities(state, result, standaloneMode);
        if (refreshQueued) {
            refreshQueued = false;
            refresh();
            return;
        }
        if (!state.complete && attempts > 0 && attempts <= backoff.length) {
            retry.interval = backoff[attempts - 1];
            retry.restart();
        }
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
