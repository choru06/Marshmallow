// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import Quickshell.Io
import "StandaloneLogic.js" as Logic

// Explicitly opt-in; this object never imports Plasma modules.
QtObject {
    id: monitor
    readonly property bool standalone: true
    readonly property bool ready: snapshot !== null
    property var snapshot: null
    readonly property var appIds: ready ? snapshot.appIds : []
    readonly property var appCounts: ready ? snapshot.appCounts : ({})
    readonly property string activeAppId: ready ? snapshot.activeAppId : ""
    readonly property string activeOutput: ready ? snapshot.activeOutput : ""
    readonly property rect activeScreen: {
        for (const screen of Quickshell.screens)
            if (screen.name === activeOutput)
                return Qt.rect(screen.x, screen.y, screen.width, screen.height);
        return Qt.rect(0, 0, 0, 0);
    }
    readonly property string executable: Quickshell.env("MARSHMALLOW_DAEMON") ||
        Quickshell.shellPath("standalone/rust/target/release/marshmallow-daemon")
    readonly property Process helper: Process {
        command: [monitor.executable]
        running: true
        stdout: SplitParser { onRead: line => monitor.snapshot = Logic.decode(line) }
        onRunningChanged: if (!running) monitor.snapshot = null
    }
}
