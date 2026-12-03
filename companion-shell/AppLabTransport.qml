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
        if (!available) return false;
        draining = true;
        token = requestToken;
        output = "";
        outputFinished = false;
        processFinished = false;
        exitCode = 0;
        exitStatus = 0;
        killDeadline.stop();
        process.command = ["python3", Quickshell.shellPath("../apps/lab/cli.py"), "--request", JSON.stringify(request)];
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
            if ((exitCode !== 0 || exitStatus !== 0) && result.ok) throw new Error("Unsuccessful exit");
        } catch (_) {
            result = {ok: false, message: "실험실 도구의 응답을 읽을 수 없습니다. 다시 시도해 주세요."};
        }
        output = "";
        outputFinished = false;
        processFinished = false;
        // Keep the transport unavailable while completion handlers run. A queue
        // can resume on availableChanged after it has handled this result.
        if (requestToken >= 0) completed(requestToken, result);
        draining = false;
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
    }
    Timer {
        // A failed executable start (python3 missing from PATH, EAGAIN, E2BIG)
        // emits neither exited nor streamFinished. Without this the transport
        // would stay draining, and App Lab unavailable, until the shell restarts.
        id: launchCheck
        objectName: "appLabLaunchCheck"
        interval: 1000
        onTriggered: {
            if (!transport.draining || process.running || transport.processFinished) return;
            transport.exitCode = -1;
            transport.processFinished = true;
            transport.outputFinished = true;
            transport.finish();
        }
    }
    Timer {
        id: deadline
        objectName: "appLabDeadline"
        interval: 30000
        onTriggered: {
            if (transport.token < 0) return;
            if (transport.processFinished && transport.outputFinished) { transport.finish(); return; }
            const requestToken = transport.token;
            transport.token = -1;
            transport.timingOut = true;
            process.running = false;
            transport.completed(requestToken, {ok: false, message: "실험실 도구가 응답하지 않습니다. 잠시 후 다시 시도해 주세요."});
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
