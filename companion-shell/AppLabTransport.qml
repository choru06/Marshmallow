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
    property int exitCode: 0
    property int exitStatus: 0
    property bool draining: false
    property bool timingOut: false
    readonly property bool available: token < 0 && !draining && !process.running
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
        exitCode = 0;
        exitStatus = 0;
        killDeadline.stop();
        process.command = ["python3", Quickshell.shellPath("../apps/lab/cli.py"), "--request", serialized];
        process.running = true;
        launchCheck.restart();
        deadline.restart();
        return true;
    }
    function finish() {
        if (!draining || timingOut || !processFinished || !outputFinished) return;
        launchCheck.stop();
        deadline.stop();
        killDeadline.stop();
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
        if (!draining || processFinished || process.running) return false;
        // FailedToStart has neither exited nor EOF. With no live child there
        // is nothing left to drain, including after the request timed out.
        exitCode = -1;
        processFinished = true;
        outputFinished = true;
        output = JSON.stringify({ok: false, message: "실험실 도구를 시작하지 못했습니다. Python 설치와 실행 권한을 확인한 뒤 다시 시도해 주세요."});
        finish();
        return true;
    }
    Process {
        id: process
        objectName: "appLabProcess"
        stdout: StdioCollector {
            onStreamFinished: {
                if (!transport.draining) return;
                transport.output = text;
                transport.outputFinished = true;
                transport.finish();
            }
        }
        // The JSON result contains user-facing errors. Do not show raw paths or tracebacks.
        stderr: StdioCollector {}
        onExited: (code, status) => {
            if (!transport.draining) return;
            transport.exitCode = code;
            transport.exitStatus = status;
            transport.processFinished = true;
            transport.finish();
        }
        onRunningChanged: {
            // Executable lookup can fail after the initial one-second probe.
            // Normal exits have already emitted exited before runningChanged.
            if (!running && transport.draining && !transport.processFinished)
                launchCheck.restart();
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
            process.running = false;
            transport.completed(requestToken, {ok: false, outcomeUnknown: true, message: "실험실 도구가 응답하지 않습니다. 적용 상태를 확인해 주세요."});
            transport.timingOut = false;
            // A timed-out process may still have buffered stdout or a late exit.
            // Wait for both to drain before another request can reuse it.
            transport.finish();
            if (transport.draining && !transport.processFinished) killDeadline.restart();
        }
    }
    Timer {
        id: killDeadline
        objectName: "appLabKillDeadline"
        interval: 3000
        onTriggered: {
            // Process.running = false sends SIGTERM. A hung helper may ignore
            // it; kill that same helper after a grace period, then still wait
            // for its exit and buffered stdout before allowing another request.
            if (transport.draining && transport.token < 0 && !transport.processFinished) process.signal(9);
        }
    }
}
