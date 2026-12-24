// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "TouchKeyboardEdits.js" as Edits

// The on-screen keyboard for ordinary apps, without its window. Keys are
// typed by the daemon's --virtual-keyboard helper, one JSON line per action.
// Until that helper says it is ready the keyboard is unavailable: an older
// daemon or a compositor without the protocol only leaves it hidden.
//
// Nothing typed is logged or kept. Only the Hangul character still being
// composed is remembered, so it can be replaced as it grows.
Scope {
    id: keyboard
    property string executable: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"
    // The user's setting. The helper runs only while it is on.
    property bool wanted: false
    // False while the session is locked, asleep or not this user's.
    property bool sessionAllowed: true
    // Changes when another app comes to the front; ends a composition.
    property string focusContext: ""
    // "idle", "starting", "ready" or "unavailable".
    property string phase: "idle"
    readonly property bool available: phase === "ready"
    // What the user asked for; `presented` is what may actually be drawn.
    property bool shown: false
    readonly property bool presented: shown && available && sessionAllowed
    property var composition: Edits.initial()
    // Starts so far without a stable run, and the current start.
    property int attempt: 0
    property int generation: 0
    // The helper's last short error code, for diagnostics only.
    property string lastError: ""
    property int startupTimeoutMs: 5000
    property int stableMs: 30000

    // Start only once every property (the executable path too) is set.
    property bool completed: false
    onWantedChanged: {
        if (!completed) return;
        if (wanted) begin();
        else retire();
    }
    Component.onCompleted: {
        completed = true;
        if (wanted) begin();
    }
    onSessionAllowedChanged: if (!sessionAllowed) hide()
    onFocusContextChanged: commitComposition()

    function begin() {
        if (phase !== "idle") return;
        attempt = 0;
        lastError = "";
        phase = "starting";
        // A helper that is still going away is replaced by the retry timer.
        if (worker.running) {
            backoff.interval = 500;
            backoff.restart();
        } else launch();
    }
    function launch() {
        if (!wanted || phase !== "starting" || worker.running) return;
        ++generation;
        worker.command = [executable, "--virtual-keyboard"];
        startup.restart();
        worker.running = true;
    }
    function relaunch() {
        if (!wanted || phase !== "starting") return;
        if (worker.running) {
            // The previous helper ignored the polite stop.
            const pid = worker.processId;
            if (Number.isSafeInteger(pid) && pid > 0) worker.signal(9);
            backoff.interval = 500;
            backoff.restart();
            return;
        }
        launch();
    }
    function retire() {
        ++generation;
        startup.stop();
        backoff.stop();
        stable.stop();
        hide();
        attempt = 0;
        phase = "idle";
        if (worker.running) worker.running = false;
    }
    // The helper did not start, said no, or went away. `finalAttempt` means another
    // start cannot help: it is not the helper, or the compositor lacks the protocol.
    function failed(finalAttempt) {
        startup.stop();
        stable.stop();
        hide();
        const delay = finalAttempt ? -1 : Edits.retryDelay(attempt);
        if (delay < 0) {
            backoff.stop();
            phase = "unavailable";
        } else {
            attempt += 1;
            phase = "starting";
            backoff.interval = delay;
            backoff.restart();
        }
        if (worker.running) worker.running = false;
    }
    function exited(launched) {
        if (launched !== generation || worker.running || backoff.running) return;
        if (phase === "starting" || phase === "ready") failed(false);
    }
    function accept(line) {
        if (!worker.running || backoff.running) return;
        if (phase === "starting") {
            const record = Edits.reply(line);
            if (record.kind === "ready") {
                startup.stop();
                phase = "ready";
                stable.restart();
                return;
            }
            lastError = record.kind === "error" ? record.error : "not-a-helper";
            failed(true);
        } else if (phase === "ready") {
            const record = Edits.reply(line);
            if (record.kind === "error") lastError = record.error;
        }
    }
    function send(requests) {
        if (!presented || !worker.running) return false;
        try {
            for (const request of requests) worker.write(Edits.line(request));
        } catch (_) {
            failed(false);
            return false;
        }
        return true;
    }
    // One key of the visible keyboard.
    function press(key) {
        if (!presented) return false;
        const result = Edits.press(composition, key);
        composition = result.state;
        return result.requests.length === 0 || send(result.requests);
    }
    // The syllable is already in the app; only stop replacing it.
    function commitComposition() {
        if (composition.composing !== "") composition = Edits.initial();
    }
    function show() {
        if (!available || !sessionAllowed) return false;
        shown = true;
        return true;
    }
    function hide() {
        commitComposition();
        shown = false;
    }
    function toggle() {
        if (shown) hide();
        else show();
        return shown;
    }
    // For the shell's IPC handler: a state word, never anything typed.
    function request(action) {
        if (action === "hide") {
            hide();
            return "hidden";
        }
        if (action !== "show" && action !== "toggle") return "invalid-action";
        if (!available) return "unavailable";
        if (!sessionAllowed) return "locked";
        if (action === "toggle" && shown) {
            hide();
            return "hidden";
        }
        shown = true;
        return "shown";
    }

    Process {
        id: worker
        objectName: "touchKeyboardWorker"
        stdinEnabled: true
        stdout: SplitParser { onRead: line => keyboard.accept(line) }
        // A helper retired with the setting has nothing left to report.
        onRunningChanged: if (!running && keyboard.phase !== "idle") {
            const launched = keyboard.generation;
            Qt.callLater(() => keyboard.exited(launched));
        }
    }
    // A helper that prints nothing is not going to become ready.
    Timer {
        id: startup
        objectName: "touchKeyboardStartup"
        interval: keyboard.startupTimeoutMs
        onTriggered: if (keyboard.phase === "starting" && !backoff.running) keyboard.failed(false)
    }
    Timer {
        id: backoff
        objectName: "touchKeyboardBackoff"
        onTriggered: keyboard.relaunch()
    }
    // Only a helper that stayed up earns a fresh set of restarts.
    Timer {
        id: stable
        objectName: "touchKeyboardStable"
        interval: keyboard.stableMs
        onTriggered: keyboard.attempt = 0
    }
}
