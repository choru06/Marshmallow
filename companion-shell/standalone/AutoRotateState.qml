// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "AutoRotateLogic.js" as Logic

// One rotation lock for the device's own screen. The daemon helper
// (`marshmallow-daemon --auto-rotate`) reads the accelerometer and turns the
// built-in panel; this only keeps it running and tells it `lock` or `unlock`.
// The helper starts locked, so a shell that cannot read its setting never
// turns the screen. While locked it leaves the sensor off.
Scope {
    id: rotate
    property var theme: null
    property string executable: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"
    // Until the saved settings are read, stay locked.
    readonly property bool locked: !theme || theme.settingsLoaded !== true || theme.rotationLock !== false
    // {sensor: "unknown"|"none"|"present", note}
    property var view: ({sensor: "unknown", note: ""})
    readonly property bool hidden: !Logic.tileVisible(view)
    readonly property bool on: !hidden && !locked
    readonly property string statusText: hidden ? "" : Logic.statusText(locked, view)
    // Restarts after an unexpected exit, then gives up until the next shell.
    property int failures: 0
    readonly property int maxFailures: 3

    onLockedChanged: send()

    // The tile's tap: lock or follow the device. Returns false when the
    // setting could not be saved.
    function toggle() {
        if (hidden || !theme || typeof theme.setOption !== "function") return false;
        return theme.setOption("rotationLock", !locked);
    }
    function send() {
        if (!worker.running) return;
        try { worker.write(Logic.command(locked)); } catch (_) {}
    }
    function accept(line) {
        const record = Logic.parseRecord(line);
        if (!record) return;
        view = Logic.apply(view, record);
    }

    Process {
        id: worker
        objectName: "autoRotateWorker"
        command: [rotate.executable, "--auto-rotate"]
        stdinEnabled: true
        stdout: SplitParser { onRead: line => rotate.accept(line) }
        // The helper starts locked; say what it should do now.
        onStarted: rotate.send()
        onExited: (code, status) => {
            // Exit 2 means this session cannot run it at all.
            rotate.failures = code === 2 ? rotate.maxFailures : rotate.failures + 1;
            rotate.view = {sensor: "unknown", note: ""};
            if (rotate.failures < rotate.maxFailures) restart.restart();
        }
    }
    Component.onCompleted: worker.running = true
    Timer {
        id: restart
        interval: 5000
        onTriggered: if (rotate.failures < rotate.maxFailures && !worker.running) worker.running = true
    }
}
