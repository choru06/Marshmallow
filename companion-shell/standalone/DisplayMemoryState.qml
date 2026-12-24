// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import ".." as Shell
import "DisplayMemoryLogic.js" as Memory
import "StandaloneLogic.js" as Standalone

// Display settings remembered per monitor, Marshmallow compositor only.
//
// "변경 유지" in the control center asks this to remember the monitor's
// confirmed settings (remember()). When a remembered monitor appears, on
// hotplug or at session start, its settings go back through the same checked
// output transaction (`--outputctl --restore`): no 15-second question, since
// the user confirmed them before, but a notice offers "되돌리기" for those
// 15 seconds (restored(), revert()). Only a monitor that just appeared is
// touched: a later change by the user stands, and a new confirmed change
// replaces the remembered one. Never in safe mode (shell.qml does not load
// this there, and the helper refuses --restore).
Scope {
    id: memory
    property var theme: null
    // Connector names of the screens the shell observes (Quickshell.screens).
    property var screenNames: []
    property var command: [Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon", "--outputctl"]
    // Outputs settle for a moment after a hotplug before they are read.
    property int settleMs: 1500

    readonly property bool loaded: !!theme && theme.settingsLoaded === true
    readonly property bool enabled: loaded && theme.displayMemoryEnabled !== false
    readonly property var entries: Memory.normalizeMemory(theme ? plainList(theme.displayMemory) : [])
    // Names whose appearance was already dealt with.
    property var handled: []
    // Names that appeared and still wait for their restore.
    property var waiting: []
    property string rememberName: ""
    property var request: null
    property bool decisionSent: false
    // The helper applied the settings and the notice was offered.
    property bool noticeShown: false
    property double noticeEnd: 0
    readonly property bool noticeActive: request !== null && noticeEnd > 0 && !decisionSent
    readonly property string noticeOutput: noticeActive ? request.output : ""
    readonly property bool busy: probe.running || worker.running || request !== null
    // A restore holds the output lock until it is kept or put back.
    readonly property bool restoring: worker.running || request !== null
    property bool started: false

    signal restored(string output)
    // Only after restored(): kept, or put back by "되돌리기" or a failure.
    signal restoreEnded(string output, bool kept)
    signal rememberFinished(string output, bool ok, string message)

    // A list that crossed a Binding or initial properties is a sequence
    // object, not a JavaScript array.
    function plainList(value) {
        try { return Array.from(value || []); } catch (_) { return []; }
    }
    function currentNames() {
        return plainList(screenNames).filter(name => typeof name === "string" && name !== "");
    }
    function remembered(row) {
        return enabled && !!Memory.entryFor(entries, row);
    }
    // Ask to remember `name` as the helper now reports it. Answers through
    // rememberFinished; false when nothing will be remembered.
    function remember(name) {
        if (!enabled || typeof name !== "string" || !name) return false;
        rememberName = name;
        Qt.callLater(next);
        return true;
    }
    function forget(row) {
        if (!loaded || !Memory.entryFor(entries, row)) return false;
        return theme.setOption("displayMemory", Memory.forget(entries, row));
    }
    function setEnabled(value) {
        return loaded && theme.setOption("displayMemoryEnabled", value === true);
    }
    // "되돌리기" while the notice is up.
    function revert() {
        if (!noticeActive || !worker.running || Date.now() >= noticeEnd) return false;
        decisionSent = true;
        try { worker.write("REVERT\n"); } catch (_) { return false; }
        return true;
    }

    onScreenNamesChanged: {
        const names = currentNames();
        // A screen that left counts as appearing when it comes back.
        handled = handled.filter(name => names.includes(name));
        waiting = waiting.filter(name => names.includes(name));
        if (started) settle.restart();
    }
    onLoadedChanged: if (started && loaded) settle.restart()
    Component.onCompleted: {
        started = true;
        if (loaded) settle.restart();
    }

    Timer {
        id: settle
        interval: memory.settleMs
        onTriggered: memory.observe()
    }
    function observe() {
        if (!loaded) return;
        const names = currentNames();
        const appeared = names.filter(name => !handled.includes(name));
        handled = names;
        if (!enabled || !appeared.length) return;
        waiting = waiting.concat(appeared.filter(name => !waiting.includes(name)));
        next();
    }
    // One helper at a time: a remember request first, then waiting restores.
    function next() {
        if (probe.running || worker.running || request !== null) return;
        if (rememberName) {
            probe.purpose = "remember";
            probe.target = rememberName;
            rememberName = "";
        } else if (enabled && waiting.length) {
            probe.purpose = "restore";
            probe.target = "";
        } else return;
        if (!probe.start(plainList(command).concat(["--preview"]))) {
            if (probe.purpose === "remember") rememberFinished(probe.target, false, "");
            probe.purpose = "";
        }
    }

    Shell.BridgeProcess {
        id: probe
        objectName: "displayMemoryProbe"
        property string purpose: ""
        property string target: ""
        onFinished: result => {
            const purpose = probe.purpose, target = probe.target;
            probe.purpose = "";
            const value = result && result.ok ? result.value : null;
            const rows = Standalone.displayPreviewRows(value);
            if (purpose === "remember") {
                const outcome = rows && memory.enabled ? Memory.remember(memory.entries, rows, target)
                    : {ok: false, reason: "", memory: memory.entries};
                // A refused settings write reports nothing as remembered.
                const ok = outcome.ok && memory.theme.setOption("displayMemory", outcome.memory) === true;
                memory.rememberFinished(target, ok, ok || !outcome.ok ? Memory.rememberMessage(outcome) : "");
            } else if (purpose === "restore") {
                memory.startRestore(rows, value);
            }
            Qt.callLater(memory.next);
        }
    }
    function startRestore(rows, value) {
        if (!rows || !enabled) {
            waiting = [];
            return;
        }
        const names = currentNames();
        const plan = Memory.restorePlan(rows, entries, waiting.filter(name => names.includes(name)));
        // Each restore changes the layout: the next is planned from a new reading.
        waiting = plan.slice(1).map(item => item.output);
        if (!plan.length) return;
        request = plan[0];
        decisionSent = false;
        noticeShown = false;
        noticeEnd = 0;
        worker.command = plainList(command).concat(["--expected-state", value.expectedState, "--apply", "--gui-confirm", "--restore",
            "--output", request.output], request.args);
        worker.running = true;
        launchCheck.restart();
    }
    function finish(kept) {
        launchCheck.stop();
        const ended = request, shown = noticeShown;
        request = null;
        noticeEnd = 0;
        noticeShown = false;
        decisionSent = false;
        // A restore refused before it changed anything (stale reading, busy
        // lock) ends quietly; one that was offered reports how it ended.
        if (ended && shown) restoreEnded(ended.output, kept);
        Qt.callLater(next);
    }
    Timer {
        id: launchCheck
        interval: 1000
        onTriggered: if (memory.request !== null && !worker.running) memory.finish(false)
    }
    Timer {
        interval: 250
        repeat: true
        running: memory.noticeEnd > 0
        onTriggered: if (Date.now() >= memory.noticeEnd) memory.noticeEnd = 0
    }
    Process {
        id: worker
        objectName: "displayMemoryApply"
        stdinEnabled: true
        property bool kept: false
        stdout: SplitParser {
            onRead: line => {
                let event;
                try { event = JSON.parse(line); } catch (_) { return; }
                const request = memory.request;
                if (!event || !request) return;
                if (event.event === "pending") {
                    if (memory.noticeEnd !== 0 || memory.decisionSent) return;
                    if (!Memory.pendingMatches(event, request)) {
                        memory.decisionSent = true;
                        try { worker.write("REVERT\n"); } catch (_) {}
                        return;
                    }
                    memory.noticeEnd = Date.now() + event.seconds * 1000;
                    memory.noticeShown = true;
                    memory.restored(request.output);
                } else if (event.event === "kept" || event.event === "reverted") {
                    worker.kept = event.event === "kept";
                }
            }
        }
        onExited: (code, status) => {
            const kept = worker.kept && code === 0 && status === 0;
            worker.kept = false;
            memory.finish(kept);
        }
    }
}
