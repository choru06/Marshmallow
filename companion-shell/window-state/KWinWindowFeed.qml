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
        const next = Logic.parseLine(line);
        if (!next)
            return;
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
            // A restarted KWin or shell session gets a few tries, further apart each time.
            if (feed.failures < 5)
                feed.retry.restart();
        }
    }

    readonly property Timer retry: Timer {
        interval: 1500 * (feed.failures + 1)
        onTriggered: {
            feed.failures += 1;
            feed.helper.running = true;
        }
    }
}
