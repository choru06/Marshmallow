// SPDX-License-Identifier: MIT
// Linux integration test. Build both Rust binaries or set MARSHMALLOW_COMPOSITOR_BIN
// and MARSHMALLOW_DAEMON to their paths. python3 on PATH must provide PySide6.
// MARSHMALLOW_REQUIRE_HEADLESS=1 makes missing prerequisites a test failure.
const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const {once} = require("node:events");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const readline = require("node:readline");
const test = require("node:test");
const {setTimeout: delay} = require("node:timers/promises");
const logic = require("./qml_js_loader")("standalone/StandaloneLogic.js");

const binary = (variable, relative) => {
    if (process.env[variable]) return process.env[variable];
    const built = path.resolve(__dirname, "..", relative);
    return fs.existsSync(built) ? built : null;
};
const compositor = binary("MARSHMALLOW_COMPOSITOR_BIN", "compositor/target/debug/marshmallow-compositor");
const daemon = binary("MARSHMALLOW_DAEMON", "companion-shell/standalone/rust/target/debug/marshmallow-daemon");
const required = process.env.MARSHMALLOW_REQUIRE_HEADLESS === "1";
const unavailable = process.platform !== "linux" || !compositor || !daemon;

test("headless Rust window records drive workspace focus and window maximization", {
    skip: !required && unavailable ? "requires Linux and both Rust binaries" : false,
    timeout: 20000,
}, async t => {
    assert.equal(process.platform, "linux", "headless contract requires Linux");
    assert.ok(compositor, "missing marshmallow-compositor binary");
    assert.ok(daemon, "missing marshmallow-daemon binary");
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mm-window-contract-"));
    const socket = "wayland-contract";
    const env = {...process.env, XDG_RUNTIME_DIR: dir, XDG_CONFIG_HOME: dir, WAYLAND_DISPLAY: socket,
        MARSHMALLOW_COMPOSITOR: "marshmallow", QT_QPA_PLATFORM: "wayland"};
    delete env.WAYLAND_SOCKET;
    const children = [];
    t.after(async () => {
        for (const child of children.reverse()) {
            if (child.pid && child.exitCode === null && child.signalCode === null) {
                const stopped = once(child, "exit");
                child.kill("SIGKILL");
                await stopped;
            }
        }
        fs.rmSync(dir, {recursive: true, force: true});
    });
    async function start(executable, args, stdio) {
        const child = spawn(executable, args, {env, stdio});
        children.push(child);
        await once(child, "spawn");
        return child;
    }
    // Window moves need the explicit compositor opt-in; the membership
    // snapshot itself is published regardless of it.
    fs.mkdirSync(path.join(dir, "marshmallow"), {recursive: true});
    fs.writeFileSync(path.join(dir, "marshmallow", "compositor.toml"), "workspace_window_control = true\n");
    const server = await start(compositor, ["--backend", "headless", "--no-autostart", "--socket", socket], "ignore");
    while (!fs.existsSync(path.join(dir, socket))) {
        assert.equal(server.exitCode, null, "headless compositor exited before binding the socket");
        await delay(20, undefined, {signal: t.signal});
    }
    const worker = await start(daemon, ["--interactive"], ["pipe", "pipe", "inherit"]);
    const lines = readline.createInterface({input: worker.stdout});
    const records = lines[Symbol.asyncIterator]();
    async function nextSnapshot(matches) {
        for (;;) {
            const {value, done} = await records.next();
            assert.ok(!done, "window daemon stopped");
            const record = JSON.parse(value);
            assert.equal(record.ok, true, value);
            if (record.kind === "action") continue;
            const state = logic.decodeValue(record);
            assert.ok(state, "QML decoder rejected " + value);
            if (matches(state)) return state;
        }
    }
    const empty = await nextSnapshot(s => s.workspaces?.length === 9);
    assert.equal(empty.windows.length, 0);
    assert.equal(empty.backend, "marshmallow");
    assert.ok(logic.canFocusWorkspace(empty.workspaces, "marshmallow:2", empty.capabilities));
    await start("python3", ["-c", [
        "from PySide6.QtWidgets import QApplication, QLabel",
        "app = QApplication([])",
        "app.setDesktopFileName('Contract.Editor')",
        "window = QLabel('Contract editor')",
        "window.show()",
        "app.exec()",
    ].join("\n")], ["ignore", "ignore", "inherit"]);
    const one = await nextSnapshot(s => s.windows.length === 1 && s.windows[0].workspaceRef === "marshmallow:1");
    assert.equal(one.windows.length, 1);
    assert.equal(one.activeAppId, "Contract.Editor");
    const [win] = one.windows;
    assert.equal(win.workspaceRef, "marshmallow:1");
    assert.ok(one.capabilities.includes("window-workspace-membership"));
    assert.ok(one.capabilities.includes("window-move-workspace-ref"));
    assert.ok(logic.canMoveToWorkspace(win, one.workspaces, "marshmallow:2", one.capabilities));
    const target = logic.layoutTarget(win, "maximize", one.capabilities);
    assert.ok(target);
    worker.stdin.write(JSON.stringify({version: 1, requestId: 1, sessionEpoch: one.sessionEpoch,
        verb: target.verb, targets: [{id: target.id, appId: target.appId}]}) + "\n");
    await nextSnapshot(s => s.windows.some(w => w.id === win.id && w.maximized));
    worker.stdin.write(JSON.stringify({version: 1, requestId: 2, sessionEpoch: one.sessionEpoch,
        verb: "move-workspace-ref", targets: [{id: win.id, appId: win.appId}],
        workspaceRef: "marshmallow:2", sourceWorkspaceRef: "marshmallow:1"}) + "\n");
    const moved = await nextSnapshot(s => s.windows.some(w => w.id === win.id && w.workspaceRef === "marshmallow:2"));
    assert.equal(moved.windows.find(w => w.id === win.id).workspaceRef, "marshmallow:2");
    worker.stdin.write(JSON.stringify({version: 1, requestId: 3, sessionEpoch: moved.sessionEpoch,
        verb: "focus-workspace", targets: [], workspaceRef: "marshmallow:2"}) + "\n");
    await nextSnapshot(s => s.workspaces?.some(ws => ws.id === "marshmallow:2" && ws.focused));
});
