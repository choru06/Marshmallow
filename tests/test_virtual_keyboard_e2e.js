// SPDX-License-Identifier: MIT
// Linux integration test: `marshmallow-daemon --virtual-keyboard` types into a
// real Qt client of the headless compositor. Build both Rust binaries or set
// MARSHMALLOW_COMPOSITOR_BIN and MARSHMALLOW_DAEMON to their paths. python3 on
// PATH must provide PySide6. MARSHMALLOW_REQUIRE_HEADLESS=1 makes a missing
// prerequisite a test failure instead of a skip.
const assert = require("node:assert/strict");
const {spawn, spawnSync} = require("node:child_process");
const {once} = require("node:events");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const readline = require("node:readline");
const test = require("node:test");
const {setTimeout: delay} = require("node:timers/promises");

const binary = (variable, relative) => {
    if (process.env[variable]) return process.env[variable];
    const built = path.resolve(__dirname, "..", relative);
    return fs.existsSync(built) ? built : null;
};
const compositor = binary("MARSHMALLOW_COMPOSITOR_BIN", "compositor/target/debug/marshmallow-compositor");
const daemon = binary("MARSHMALLOW_DAEMON", "companion-shell/standalone/rust/target/debug/marshmallow-daemon");
const required = process.env.MARSHMALLOW_REQUIRE_HEADLESS === "1";
const missing = process.platform !== "linux" ? "Linux"
    : !compositor || !daemon ? "both Rust binaries"
    : spawnSync("python3", ["-c", "import PySide6.QtWidgets"], {stdio: "ignore"}).status !== 0 ? "PySide6 for python3"
    : "";

// A focused text field that reports, one JSON object per line, its text at
// every change, Return, and whether it has keyboard focus.
const FIELD = [
    "import json, sys",
    "from PySide6.QtGui import QGuiApplication",
    "from PySide6.QtWidgets import QApplication, QLineEdit",
    "def say(**record):",
    "    sys.stdout.write(json.dumps(record) + '\\n')",
    "    sys.stdout.flush()",
    "app = QApplication([])",
    "app.setDesktopFileName('Contract.Typing')",
    "field = QLineEdit()",
    "field.textChanged.connect(lambda text: say(event='text', text=text))",
    "field.returnPressed.connect(lambda: say(event='return', text=field.text()))",
    "def focus(*_):",
    "    say(event='focus', active=QGuiApplication.focusWindow() is not None, focused=field.hasFocus())",
    "app.focusWindowChanged.connect(focus)",
    "app.focusChanged.connect(focus)",
    "field.resize(480, 64)",
    "field.show()",
    "field.setFocus()",
    "focus()",
    "sys.exit(app.exec())",
].join("\n");

test("the virtual keyboard daemon types Hangul, named keys and shortcuts into the focused Qt field", {
    skip: !required && missing ? `requires ${missing}` : false,
    timeout: 120000,
}, async t => {
    assert.equal(missing, "", `the headless typing contract requires ${missing}`);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mm-virtual-keyboard-"));
    const socket = "wayland-typing";
    const env = {...process.env, XDG_RUNTIME_DIR: dir, XDG_CONFIG_HOME: dir, WAYLAND_DISPLAY: socket,
        MARSHMALLOW_COMPOSITOR: "marshmallow", QT_QPA_PLATFORM: "wayland"};
    // Nothing of the host session may sit between the keys and the field.
    for (const inherited of ["WAYLAND_SOCKET", "QT_IM_MODULE", "QT_IM_MODULES"]) delete env[inherited];
    const children = [];
    const log = [];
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
    // The last stderr lines of every process, shown only when the test fails.
    async function start(name, executable, args, stdin, stdout) {
        const child = spawn(executable, args, {env, stdio: [stdin, stdout, "pipe"]});
        children.push(child);
        readline.createInterface({input: child.stderr}).on("line", line => {
            log.push(`${name}: ${line}`);
            if (log.length > 80) log.shift();
        });
        await once(child, "spawn");
        return child;
    }
    function records(stream) {
        const feed = {seen: [], closed: false};
        readline.createInterface({input: stream}).on("line", line => {
            try {
                feed.seen.push(JSON.parse(line));
            } catch {
                feed.seen.push({unparsed: line});
            }
        }).on("close", () => { feed.closed = true; });
        return feed;
    }
    // The position after the first record from `from` on that matches.
    async function wait(feed, from, matches, what, limit = 20000) {
        const deadline = Date.now() + limit;
        for (;;) {
            for (let index = from; index < feed.seen.length; index++) {
                if (matches(feed.seen[index])) return index + 1;
            }
            const recent = JSON.stringify(feed.seen.slice(-6));
            assert.ok(!feed.closed, `${what}: the output ended; last records ${recent}`);
            assert.ok(Date.now() < deadline, `${what}: nothing within ${limit} ms; last records ${recent}`);
            await delay(20, undefined, {signal: t.signal});
        }
    }

    try {
        const server = await start("compositor", compositor,
            ["--backend", "headless", "--no-autostart", "--socket", socket], "ignore", "ignore");
        while (!fs.existsSync(path.join(dir, socket))) {
            assert.equal(server.exitCode, null, "headless compositor exited before binding the socket");
            await delay(20, undefined, {signal: t.signal});
        }
        const client = await start("field", "python3", ["-c", FIELD], "ignore", "pipe");
        const typed = records(client.stdout);
        let read = await wait(typed, 0, record => record.event === "focus" && record.focused,
            "keyboard focus on the Qt field", 30000);
        const field = async (matches, what) => {
            read = await wait(typed, read, matches, what);
            return typed.seen[read - 1];
        };
        const shows = text => field(record => record.event === "text" && record.text === text,
            `the field showing ${JSON.stringify(text)}`);

        const keyboard = await start("daemon", daemon, ["--virtual-keyboard"], "pipe", "pipe");
        const replies = records(keyboard.stdout);
        await wait(replies, 0, () => true, "the first line of the virtual keyboard daemon");
        assert.deepEqual(replies.seen[0], {version: 1, kind: "virtual-keyboard", ok: true, ready: true});
        let sent = 0;
        async function request(body, expected = {ok: true}) {
            const id = ++sent;
            keyboard.stdin.write(JSON.stringify({...body, id}) + "\n");
            const at = await wait(replies, 1, reply => reply.id === id, `the reply to ${JSON.stringify(body)}`);
            assert.deepEqual(replies.seen[at - 1], {version: 1, kind: "virtual-keyboard", ...expected, id});
        }

        // ASCII and jamo have keys of their own; the syllables need a new keymap.
        await request({kind: "edit", text: "abc 한글"});
        await shows("abc 한글");
        await request({kind: "edit", backspaces: 1, text: "자"});
        await shows("abc 한자");
        await request({kind: "key", name: "Return"});
        await field(record => record.event === "return" && record.text === "abc 한자", "returnPressed after Return");

        // Ctrl+A selects everything, so the next text replaces it. 120 new
        // syllables are more than the keymap can borrow keys for at once: the
        // keymap changes again in the middle of this one edit.
        const many = Array.from({length: 120}, (_, index) => String.fromCharCode(0xAC00 + 28 * index + 1)).join("");
        await request({kind: "key", name: "a", modifiers: ["ctrl"]});
        await request({kind: "edit", text: many});
        await shows(many);
        await request({kind: "key", name: "a", modifiers: ["ctrl"]});
        await request({kind: "edit", text: "새 글!ㅎ"});
        await shows("새 글!ㅎ");
        await request({kind: "key", name: "BackSpace"});
        await request({kind: "key", name: "BackSpace"});
        await shows("새 글");
        await request({kind: "key", name: "?"});
        await shows("새 글?");

        // Refused requests are answered and change nothing.
        keyboard.stdin.write("not json\n");
        const refused = await wait(replies, 1, reply => reply.error === "invalid-json", "the reply to a malformed line");
        assert.deepEqual(replies.seen[refused - 1], {version: 1, kind: "virtual-keyboard", ok: false, error: "invalid-json"});
        await request({kind: "key", name: "F13"}, {ok: false, error: "unknown-key"});
        await request({kind: "key", name: "a", modifiers: ["hyper"]}, {ok: false, error: "invalid-modifiers"});
        await request({kind: "edit", text: "x\u0007"}, {ok: false, error: "unsupported-character"});
        await request({kind: "edit", backspaces: 65}, {ok: false, error: "invalid-backspaces"});
        await request({kind: "edit", text: "끝"});
        await shows("새 글?끝");

        const ended = once(keyboard, "exit", {signal: AbortSignal.timeout(10000)});
        keyboard.stdin.end();
        assert.deepEqual(await ended, [0, null], "the daemon must exit cleanly when its input ends");
    } catch (error) {
        console.error(log.join("\n"));
        throw error;
    }
});
