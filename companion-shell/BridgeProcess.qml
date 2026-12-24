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
    // Set only in the standalone session, whose daemon replaces Python helpers.
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    property string compositor: Quickshell.env("MARSHMALLOW_COMPOSITOR") || ""
    readonly property bool standaloneSession: Quickshell.env("MARSHMALLOW_STANDALONE") === "1"
    property bool active: false
    property bool timedOut: false
    property int serial: 0
    // Non-notifying gate: reject reentry while retiring the old result.
    readonly property var completionGate: ({busy:false,launching:false,environmentDirty:false})
    readonly property bool running: active || worker.running
    signal finished(var result)

    Component {
        id: environmentCarrier
        Process {}
    }
    function setEnvironment(values) {
        const overrides = Object.keys(values).length !== 0;
        if (!overrides && !completionGate.environmentDirty) return;
        // Qt 6.8 cannot assign a JS object directly to Quickshell's
        // QVariantHash property. Initial properties take the native
        // conversion path, preserving strings and null (unset).
        const carrier = environmentCarrier.createObject(request, overrides ? {environment: values} : {});
        if (!carrier) throw new Error("Unable to prepare helper environment");
        try {
            completionGate.environmentDirty = true;
            worker.environment = carrier.environment;
            completionGate.environmentDirty = overrides;
        } finally {
            carrier.destroy();
        }
    }

    function start(command) { return startWithEnvironment(command, {}); }
    // Some helpers take private payloads through their environment, not argv.
    // Reset it for every accepted request and release it before completion.
    function startWithEnvironment(command, environment) {
        if (running || completionGate.busy || completionGate.launching) return false;
        completionGate.launching = true;
        // Reserve both validation and process setup: caller accessors and
        // property change handlers can reenter before active is published.
        try {
            const launch = Logic.copyLaunch(command, environment, request.daemon, request.compositor, request.standaloneSession);
            if (!launch) return false;
            setEnvironment(launch.environment);
            worker.command = launch.command;
            timedOut = false;
            worker.reply = "";
            worker.outputDone = false;
            worker.exitDone = false;
            worker.signaledPid = 0;
            worker.ticket = ++serial;
            active = true;
        } catch (_) {
            try { setEnvironment({}); } catch (_) {}
            return false;
        } finally {
            completionGate.launching = false;
        }
        // Arm before requesting the process: a synchronous exit callback
        // can retire both timers without start rearming them afterward.
        launchCheck.restart();
        deadline.restart();
        worker.running = true;
        return true;
    }
    function complete(ticket, exitCode, exitStatus) {
        if (!active || ticket !== worker.ticket || completionGate.busy || completionGate.launching || worker.running) return;
        completionGate.busy = true;
        if (worker.exitDone) {
            exitCode = worker.resultCode;
            exitStatus = worker.resultStatus;
        }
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
        // A cleanup failure must not suppress completion. The dirty flag
        // requires a fresh environment before any next launch can proceed.
        try { setEnvironment({}); } catch (_) {}
        active = false;
        completionGate.busy = false;
        finished(result);
    }

    // Minimal Process test doubles may not publish a PID notify signal.
    Connections {
        target: worker
        ignoreUnknownSignals: true
        function onProcessIdChanged() {
            if (request.timedOut && worker.running && Number.isSafeInteger(worker.processId) && worker.processId > 0)
                request.terminateTimedOut(worker.ticket);
        }
    }

    Process {
        id: worker
        objectName: "bridgeWorker"
        property string reply: ""
        property int ticket: 0
        property double signaledPid: 0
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
        onRunningChanged: request.workerStateChanged(worker.ticket)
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
    function checkLaunch(ticket = worker.ticket) {
        if (active && ticket === worker.ticket && !worker.running && !worker.exitDone)
            complete(ticket, -1, 0);
    }
    function workerStateChanged(ticket) {
        if (!active || ticket !== worker.ticket || worker.exitDone) return;
        // FailedToStart only emits runningChanged. It may occur after the
        // one-shot launch watchdog. Defer so a normal exit can publish its
        // result first; the captured ticket cannot retire another request.
        if (!worker.running) Qt.callLater(() => request.checkLaunch(ticket));
        // The independent processIdChanged also covers a late PID.
        else if (timedOut) terminateTimedOut(ticket);
    }
    function terminateTimedOut(ticket) {
        if (!active || ticket !== worker.ticket || worker.exitDone || !timedOut) return;
        if (!worker.running) {
            complete(ticket, -1, 0);
            return;
        }
        // running can describe a QProcess before it has a PID. Never pass
        // zero/invalid PID through signal(), which forwards to Unix kill().
        const pid = worker.processId;
        if (Number.isSafeInteger(pid) && pid > 0) {
            if (worker.signaledPid === pid) return;
            worker.signaledPid = pid;
            worker.signal(9);
        } else worker.running = false;
    }
    // Stop the running helper as its deadline would; it finishes with
    // {ok:false, error:"timeout"}. Callers that cancel know they asked.
    function cancel() {
        if (!active || worker.exitDone || timedOut) return false;
        expire(worker.ticket);
        return true;
    }
    function expire(ticket) {
        // Ignore an already observed exit and reentrant timeout publication.
        if (!active || ticket !== worker.ticket || worker.exitDone || timedOut) return;
        timedOut = true;
        terminateTimedOut(ticket);
    }
    Timer {
        id: launchCheck
        objectName: "bridgeLaunchCheck"
        interval: 1000
        onTriggered: request.checkLaunch()
    }
    Timer {
        id: deadline
        interval: request.timeoutMs
        onTriggered: request.expire(worker.ticket)
    }
}
