// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "BridgeRequestLogic.js" as Logic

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

    function start(command) { return startWithEnvironment(command, {}); }
    // Some helpers take private payloads through their environment, not argv.
    // Reset it for every accepted request and release it before completion.
    function startWithEnvironment(command, environment) {
        if (running) return false;
        let launch;
        try { launch = Logic.copyLaunch(command, environment); } catch (_) { return false; }
        if (!launch) return false;
        active = true;
        timedOut = false;
        worker.reply = "";
        worker.outputDone = false;
        worker.exitDone = false;
        worker.ticket = ++serial;
        worker.command = launch.command;
        worker.environment = launch.environment;
        // Arm before requesting the process: a synchronous exit callback
        // can retire both timers without start rearming them afterward.
        launchCheck.restart();
        deadline.restart();
        worker.running = true;
        return true;
    }
    function complete(ticket, exitCode, exitStatus) {
        if (!active || ticket !== worker.ticket) return;
        launchCheck.stop();
        deadline.stop();
        drain.stop();
        let result = null;
        try { result = JSON.parse(worker.reply); } catch (_) {}
        worker.reply = "";
        const valid = result !== null && typeof result === "object" && !Array.isArray(result)
                      && typeof result.ok === "boolean";
        if (timedOut) result = {ok: false, error: "timeout"};
        else if (exitStatus !== 0 || exitCode !== 0) {
            // Keep the bridge's specific, user-facing error on a normal error
            // exit; never accept an ok:true reply from a failed/crashed helper.
            if (!valid || result.ok || exitStatus !== 0) result = {ok: false, error: "process-exit"};
        } else if (!valid) result = {ok: false, error: "invalid-response"};
        worker.environment = {};
        active = false;
        finished(result);
    }

    Process {
        id: worker
        objectName: "bridgeWorker"
        property string reply: ""
        property int ticket: 0
        property bool outputDone: false
        property bool exitDone: false
        property int resultCode: -1
        property int resultStatus: 0
        stdout: StdioCollector {
            onStreamFinished: {
                if (!request.active || worker.outputDone) return;
                worker.reply = text;
                worker.outputDone = true;
                if (worker.exitDone) request.finishWhenReady();
            }
        }
        onExited: (exitCode, exitStatus) => {
            if (!request.active || worker.exitDone) return;
            worker.resultCode = exitCode;
            worker.resultStatus = exitStatus;
            worker.exitDone = true;
            // The execution deadline no longer owns a completed process.
            // Its final stdout may still be delivered during the bounded drain.
            launchCheck.stop();
            deadline.stop();
            if (worker.outputDone || request.timedOut || exitStatus !== 0) request.finishWhenReady();
            else drain.restart();
        }
    }
    function finishWhenReady() {
        const ticket = worker.ticket, code = worker.resultCode, status = worker.resultStatus;
        Qt.callLater(() => request.complete(ticket, code, status));
    }
    Timer {
        id: drain
        interval: 500
        onTriggered: request.finishWhenReady()
    }
    Timer {
        id: launchCheck
        objectName: "bridgeLaunchCheck"
        interval: 1000
        // An exited helper may still be waiting for its final stdout.
        onTriggered: if (request.active && !worker.running && !worker.exitDone) request.complete(worker.ticket, -1, 0)
    }
    Timer {
        id: deadline
        interval: request.timeoutMs
        onTriggered: {
            // Ignore a deadline already queued when exit was observed.
            if (!request.active || worker.exitDone) return;
            request.timedOut = true;
            if (worker.running) worker.signal(9);
            else request.complete(worker.ticket, -1, 0);
        }
    }
}
