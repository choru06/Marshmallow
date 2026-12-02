// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io

// A JSON reply is usable only after its helper exits successfully. EOF can
// precede exit, and a failed executable start does not emit Process.exited.
Scope {
    id: request
    property int timeoutMs: 45000
    property bool active: false
    property bool timedOut: false
    property int serial: 0
    readonly property bool running: active || worker.running
    signal finished(var result)

    function start(command) {
        if (running || !Array.isArray(command) || !command.length) return false;
        active = true;
        timedOut = false;
        worker.reply = "";
        worker.ticket = ++serial;
        worker.command = command;
        worker.running = true;
        launchCheck.restart();
        deadline.restart();
        return true;
    }
    function complete(ticket, exitCode, exitStatus) {
        if (!active || ticket !== worker.ticket) return;
        launchCheck.stop();
        deadline.stop();
        let result = null;
        try { result = JSON.parse(worker.reply); } catch (_) {}
        const valid = result !== null && typeof result === "object" && !Array.isArray(result)
                      && typeof result.ok === "boolean";
        if (timedOut) result = {ok: false, error: "timeout"};
        else if (exitStatus !== 0 || exitCode !== 0) {
            // Keep the bridge's specific, user-facing error on a normal error
            // exit; never accept an ok:true reply from a failed/crashed helper.
            if (!valid || result.ok || exitStatus !== 0) result = {ok: false, error: "process-exit"};
        } else if (!valid) result = {ok: false, error: "invalid-response"};
        active = false;
        finished(result);
    }

    Process {
        id: worker
        objectName: "bridgeWorker"
        property string reply: ""
        property int ticket: 0
        stdout: StdioCollector { onStreamFinished: worker.reply = text }
        onExited: (exitCode, exitStatus) => {
            const completed = ticket;
            Qt.callLater(() => request.complete(completed, exitCode, exitStatus));
        }
    }
    Timer {
        id: launchCheck
        interval: 1000
        onTriggered: if (request.active && !worker.running) request.complete(worker.ticket, -1, 0)
    }
    Timer {
        id: deadline
        interval: request.timeoutMs
        onTriggered: {
            request.timedOut = true;
            if (worker.running) worker.signal(9);
            else request.complete(worker.ticket, -1, 0);
        }
    }
}
