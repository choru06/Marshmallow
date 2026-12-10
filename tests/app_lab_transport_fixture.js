// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/AppLabTransport.qml"), "utf8").replace(/\r\n/g, "\n");

// Shared deterministic transport fixture: execute the production QML state
// machine, with only the process, timer and Loader boundaries substituted.
function transportFixture() {
    const state = {
        token: -1, output: "", outputFinished: false, processFinished: false,
        processStarted: false, exitCode: 0, exitStatus: 0, draining: false, timingOut: false,
        Quickshell: {shellPath: value => value}, results: [], workers: []
    };
    function newWorker() {
        const worker = {running: false, command: [], signals: [],
            signal(number) { this.signals.push(number); }};
        state.workers.push(worker);
        return worker;
    }
    state.process = newWorker();
    state.workerLoader = {set active(value) { state.process = value ? newWorker() : null; }};
    Object.defineProperty(state, "available", {get() {
        return state.token < 0 && !state.draining && !!state.process && !state.process.running;
    }});
    for (const name of ["launchCheck", "deadline", "killDeadline", "drainDeadline"])
        state[name] = {running: false, stop() { this.running = false; }, restart() { this.running = true; }};
    state.completed = (token, result) => state.results.push({token, result});
    state.transport = state;
    const names = ["run", "finish", "finishFailedStart", "acceptStarted", "acceptOutput",
        "acceptExit", "workerRunningChanged", "recoverMissingOutput"];
    const functions = names.map(name => {
        const start = source.indexOf("    function " + name + "(");
        assert.ok(start >= 0, name);
        const end = source.indexOf("\n    }", start);
        assert.ok(end > start, name);
        return source.slice(start, end + 6);
    });
    Object.assign(state, new Function("state", "with (state) {\n" + functions.join("\n")
        + "\nreturn {" + names.join(",") + "}; }")(state));
    // Run the actual deadline body, not a second timeout implementation.
    const deadline = source.match(/id: deadline[\s\S]*?onTriggered: \{\n([\s\S]*?)\n        \}/);
    assert.ok(deadline);
    const timeout = new Function("state", "with (state) {" + deadline[1] + "}");
    return {
        state, run: id => state.run(id, {op:"launch"}),
        started: () => state.acceptStarted(state.process),
        running(value) { state.process.running = value; state.workerRunningChanged(state.process); },
        output: value => state.acceptOutput(state.process, value),
        exit: (code = 0, status = 0) => state.acceptExit(state.process, code, status),
        deadline() { state.deadline.stop(); timeout(state); },
        recover() { state.drainDeadline.stop(); return state.recoverMissingOutput(); }
    };
}

module.exports = {transportFixture};
