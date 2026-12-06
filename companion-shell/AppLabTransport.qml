// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io

Scope {
    id: transport
    property int token: -1
    property string output: ""
    property bool outputFinished: false
    property bool processFinished: false
    property bool processStarted: false
    property int exitCode: 0
    property int exitStatus: 0
    property bool draining: false
    property bool timingOut: false
    readonly property var process: workerLoader.item
    readonly property bool available: token < 0 && !draining && !!process && !process.running
    signal completed(int token, var result)

    function run(requestToken, request) {
        if (!available || !Number.isInteger(requestToken) || requestToken < 0 || requestToken > 2147483647) return false;
        // Serialize before changing the transport state: circular objects, an
        // invalid request, or a throwing toJSON cannot leave the queue draining.
        let serialized;
        try {
            if (!request || typeof request !== "object" || Array.isArray(request)) return false;
            serialized = JSON.stringify(request);
            const decoded = JSON.parse(serialized);
            if (!decoded || typeof decoded !== "object" || Array.isArray(decoded)) return false;
        } catch (_) { return false; }
        draining = true;
        token = requestToken;
        output = "";
        outputFinished = false;
        processFinished = false;
        processStarted = false;
        exitCode = 0;
        exitStatus = 0;
        killDeadline.stop();
        drainDeadline.stop();
        process.command = ["python3", Quickshell.shellPath("../apps/lab/cli.py"), "--request", serialized];
        process.running = true;
        if (!processStarted && !outputFinished) launchCheck.restart();
        deadline.restart();
        return true;
    }
    function finish() {
        if (!draining || timingOut || !processFinished || !outputFinished) return;
        launchCheck.stop();
        deadline.stop();
        killDeadline.stop();
        drainDeadline.stop();
        const requestToken = token;
        token = -1;
        let result;
        try {
            result = JSON.parse(output);
            if (!result || typeof result !== "object" || Array.isArray(result) || typeof result.ok !== "boolean")
                throw new Error("Invalid response");
            // QProcess::NormalExit is 0; an exit code is meaningful only then.
            if (exitStatus !== 0 || (exitCode !== 0 && result.ok)) throw new Error("Unsuccessful exit");
        } catch (_) {
            result = {ok: false, outcomeUnknown: true, message: "실험실 도구의 응답을 읽을 수 없습니다. 적용 상태를 확인해 주세요."};
        }
        output = "";
        outputFinished = false;
        processFinished = false;
        // Keep the transport unavailable while completion handlers run. A queue
        // can resume on availableChanged after it has handled this result.
        if (requestToken >= 0) completed(requestToken, result);
        draining = false;
    }
    function finishFailedStart() {
        if (!draining || processFinished || processStarted || outputFinished || !process || process.running) return false;
        // A genuine FailedToStart has no started, exited or EOF evidence.
        // A stopped flag alone is not proof that a child never executed.
        exitCode = -1;
        processFinished = true;
        outputFinished = true;
        output = JSON.stringify({ok: false, message: "실험실 도구를 시작하지 못했습니다. Python 설치와 실행 권한을 확인한 뒤 다시 시도해 주세요."});
        finish();
        return true;
    }
    function acceptStarted(worker) {
        if (!draining || !worker || worker !== process) return;
        processStarted = true;
        launchCheck.stop();
    }
    function acceptOutput(worker, reply) {
        if (!draining || !worker || worker !== process) return;
        output = reply;
        outputFinished = true;
        launchCheck.stop();
        finish();
    }
    function acceptExit(worker, code, status) {
        if (!draining || !worker || worker !== process || processFinished) return;
        exitCode = code;
        exitStatus = status;
        processFinished = true;
        launchCheck.stop();
        killDeadline.stop();
        finish();
        if (draining && !outputFinished) drainDeadline.restart();
    }
    function workerRunningChanged(worker) {
        if (!worker || worker !== process || worker.running || !draining) return;
        // FailedToStart can happen after the initial executable probe.
        if (!processFinished && !processStarted && !outputFinished) launchCheck.restart();
        else if (processFinished && !outputFinished && !drainDeadline.running) drainDeadline.restart();
    }
    function recoverMissingOutput() {
        // Only a confirmed, stopped child can be retired. A timeout alone is
        // not proof that the child has exited or that its side effect failed.
        if (!draining || timingOut || !processFinished || outputFinished
                || !process || process.running) return false;
        launchCheck.stop();
        deadline.stop();
        killDeadline.stop();
        drainDeadline.stop();
        const requestToken = token;
        token = -1;
        output = "";
        outputFinished = false;
        processFinished = false;
        // Detach the old collectors rather than reusing them: a late EOF from
        // the retired process must never complete a newer request.
        workerLoader.active = false;
        workerLoader.active = true;
        if (requestToken >= 0)
            completed(requestToken, {ok: false, outcomeUnknown: true,
                message: "실험실 도구의 응답을 확인하지 못했습니다. 적용 상태를 확인해 주세요."});
        draining = false;
        return true;
    }
    Loader {
        id: workerLoader
        sourceComponent: Component {
            Process {
                id: worker
                objectName: "appLabProcess"
                stdout: StdioCollector {
                    onStreamFinished: transport.acceptOutput(worker, text)
                }
                // Never display the helper's raw paths or tracebacks.
                stderr: StdioCollector {}
                onStarted: transport.acceptStarted(worker)
                onExited: (code, status) => transport.acceptExit(worker, code, status)
                onRunningChanged: transport.workerRunningChanged(worker)
            }
        }
    }
    Timer {
        // A failed executable start (python3 missing from PATH, EAGAIN, E2BIG)
        // emits neither exited nor streamFinished. Without this the transport
        // would stay draining, and App Lab unavailable, until the shell restarts.
        id: launchCheck
        objectName: "appLabLaunchCheck"
        interval: 1000
        onTriggered: transport.finishFailedStart()
    }
    Timer {
        id: deadline
        objectName: "appLabDeadline"
        interval: 30000
        onTriggered: {
            if (transport.token < 0) return;
            if (transport.processFinished && transport.outputFinished) { transport.finish(); return; }
            if (transport.finishFailedStart()) return;
            launchCheck.stop();
            const requestToken = transport.token;
            transport.token = -1;
            transport.timingOut = true;
            if (!transport.processFinished) process.running = false;
            transport.completed(requestToken, {ok: false, outcomeUnknown: true, message: "실험실 도구가 응답하지 않습니다. 적용 상태를 확인해 주세요."});
            transport.timingOut = false;
            // A timed-out process may still have buffered stdout or a late exit.
            // Wait for both to drain before another request can reuse it.
            transport.finish();
            if (transport.draining && !transport.processFinished) killDeadline.restart();
            else if (transport.draining && !transport.outputFinished && !drainDeadline.running) drainDeadline.restart();
        }
    }
    Timer {
        id: drainDeadline
        objectName: "appLabDrainDeadline"
        interval: 3000
        onTriggered: transport.recoverMissingOutput()
    }
    Timer {
        id: killDeadline
        objectName: "appLabKillDeadline"
        interval: 3000
        onTriggered: {
            // Process.running = false sends SIGTERM. A hung helper may ignore
            // it; kill that same helper after a grace period, then still wait
            // for its exit; a separate grace handles missing stdout EOF.
            if (transport.draining && transport.token < 0 && !transport.processFinished) process.signal(9);
        }
    }
}
