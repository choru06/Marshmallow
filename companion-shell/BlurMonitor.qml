import QtQuick
import Quickshell
import Quickshell.Io

// Follows whether the compositor can blur behind shell surfaces. The helper
// exits when its Wayland connection closes (KWin restarted) or on a malformed
// event; while blur is wanted it is started again after a growing pause.
Process {
    id: monitor
    property bool wanted: false
    property bool available: false
    property int restarts: 0
    property double startedAt: 0
    readonly property var backoff: [1000, 2000, 5000, 10000, 30000]
    readonly property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    command: daemon ? [daemon, "--blur-watch"] : ["python3", Quickshell.shellPath("blur-capability.py")]
    function follow() {
        if (wanted && !running) {
            startedAt = Date.now();
            running = true;
        } else if (!wanted) {
            retry.stop();
            restarts = 0;
            available = false;
            running = false;
        }
    }
    onWantedChanged: follow()
    Component.onCompleted: follow()
    onRunningChanged: {
        if (running) return;
        available = false;
        if (!wanted) return;
        // A helper that ran for a while was healthy: start again quickly.
        if (Date.now() - startedAt > 30000) restarts = 0;
        retry.interval = backoff[Math.min(restarts, backoff.length - 1)];
        restarts += 1;
        retry.restart();
    }
    stdout: SplitParser {
        onRead: line => {
            // A queued line from the old process must not restore blur after stop.
            if (monitor.wanted && monitor.running) monitor.available = line.trim() === "1";
        }
    }
    property Timer retry: Timer { onTriggered: monitor.follow() }
}
