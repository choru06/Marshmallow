// SPDX-License-Identifier: MIT
pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io
import "WindowStateLogic.js" as Logic

// One KWin report stream for every output. Until the first report, and whenever the
// helper is gone, `ready` is false and screens fall back to the active task.
QtObject {
    id: feed

    property bool ready: false
    property bool showingDesktop: false
    property var screens: ({})
    property string status: "starting"
    property int failures: 0

    function accept(line) {
        if (!helper.running) return;
        const next = Logic.parseLine(line);
        if (!next) {
            ready = false;
            status = "invalid-report";
            return;
        }
        if (!next.ok) {
            ready = false;
            status = next.error;
            return;
        }
        if (JSON.stringify(next.screens) !== JSON.stringify(screens))
            screens = next.screens;
        showingDesktop = next.showingDesktop;
        failures = 0;
        status = "kwin";
        ready = true;
    }

    readonly property Process helper: Process {
        command: ["python3", Quickshell.shellPath("window-state/windowstate.py")]
        running: true
        stdout: SplitParser { onRead: line => feed.accept(line) }
        onRunningChanged: {
            if (running)
                return;
            feed.ready = false;
            if (feed.status === "kwin" || feed.status === "starting")
                feed.status = "stopped";
            // A compositor may come back minutes later. Retry indefinitely at
            // a bounded interval, rather than permanently disabling the feed.
            feed.retry.restart();
        }
    }

    readonly property Timer retry: Timer {
        interval: Math.min(30000, 1500 * Math.pow(2, Math.min(feed.failures, 5)))
        onTriggered: {
            if (feed.helper.running) return;
            feed.failures = Math.min(feed.failures + 1, 5);
            feed.helper.running = true;
        }
    }
}
