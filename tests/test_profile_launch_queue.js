// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const {transportFixture} = require("./app_lab_transport_fixture");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/app-launch/AppLauncher.qml"), "utf8");

// The same Quickshell type is visible to the queue and every display endpoint.
class DesktopEntry {}

// Exercise the exact QML functions with a deterministic clock and the
// transport boundary replaced. Qt signal/timer integration is tested separately.
function fixture() {
    let now = 1000;
    const state = {
        queuedProfiles: [], launchToken: 0, profileBusy: false, activeProfile: null, drainingProfile: null,
        dark: false, sharedLauncher: null, originId: 0, nextOriginId: 0,
        profileQueueTimeout: 8000, profileWindowTimeout: 10000, visibleAppIds: [], awaitingWindows: [],
        recentDispatches: [], exactAppIds: false, Date: {now: () => now},
        Artwork: {AppIcons: {entries: {}, profiles: {a: "p-a", b: "p-b", c: "p-c", A: "p-A"},
            desktopSources: null, refreshes: 0, requestDesktopSources() { ++this.refreshes; }}},
        profileTransport: {item: {available: true, run(token, payload) {
            state.started.push(payload.appId);
            return state.accept;
        }}},
        Qt: {styleHints: {mouseDoubleClickInterval: 375}, callLater() {}, md5: text => require("node:crypto").createHash("md5").update(text).digest("hex")},
        DesktopEntry,
        desktopFiles: {},
        readFile: url => state.desktopFiles[url] || "",
        StandardPaths: {ApplicationsLocation: 0, LocateDirectory: 1, findExecutable: name => "file:///usr/bin/" + name,
            locate(_, name) {
                const url = "file:///data/applications/" + name;
                return state.desktopFiles[url] ? url : "";
            }},
        started: [], failed: [], notices: [], uncertain: [], handedOff: [], routed: [], listeners: [], accept: true,
        routedProfileResult(...args) {
            state.routed.push(args);
            for (const listener of state.listeners) listener.receiveProfileResult(...args);
        },
        launchFailed(id, name, message) { state.failed.push(id); state.notices.push([id, name, message]); },
        launchOutcomeUnknown(id) { state.uncertain.push(id); },
        profileLaunchAccepted(id) { state.handedOff.push(id); },
        setNow(value) { now = value; }
    };
    const names = ["launch", "launchWithResult", "launchFor", "settleLaunch", "desktopEntryKeys", "desktopSelection", "registerOrigin", "receiveProfileResult", "notifyProfileResult", "reportProfileResult",
        "flushProfiles", "hasPendingProfile", "expireQueuedProfiles", "completeProfile", "transportAvailable",
        "hasVisibleProfileWindow", "profileWindowWaitRemaining", "pruneWindowWaits", "hasRecentDispatch"];
    const functions = names.map(name => {
        const start = source.indexOf("    function " + name + "(");
        assert.ok(start >= 0, name);
        const end = source.indexOf("\n    }", start);
        assert.ok(end > start, name);
        return source.slice(start, end + 6).replace(/: (var|bool|string|void|int)(?=[,)\s])/g, "");
    });
    const api = new Function("state", "with (state) {\n" + functions.join("\n")
        + "\nreturn {" + names.join(",") + "}; }")(state);
    return {state, ...api, click(id) { api.launch({id}, false, ""); },
        complete() { api.completeProfile(state.launchToken, {ok: true}); },
        seeWindows(ids) { state.visibleAppIds = ids; api.pruneWindowWaits(now); }};
}

// The helpers a themed launch checks, with Quickshell and the file system replaced.
function styledFixture(overrides = {}) {
    const native = "/usr/bin/dolphin";
    const desktop = "/usr/share/applications/org.kde.dolphin.desktop";
    const state = Object.assign({
        dark: false, files: {
            ["file://" + desktop]: "[Desktop Entry]\nType=Application\nExec=dolphin %u\n",
            "/shell/../apps/styles/Mint.qss": "QWidget {}", "/shell/../apps/styles/MintDark.qss": "QWidget {}"
        },
        readFile: path => state.files[path] || "",
        StandardPaths: {ApplicationsLocation: 0,
            findExecutable: name => name === "dolphin" ? "file://" + native : "", locate: () => "file://" + desktop},
        Quickshell: {shellPath: path => "/shell/" + path}
    }, overrides);
    const functions = ["desktopEntryKeys", "usesNativeExec", "isBaseCommand", "styledCommand"].map(name => {
        const start = source.indexOf("    function " + name + "(");
        return source.slice(start, source.indexOf("\n    }", start) + 6)
            .replace(/: (var|bool|string|DesktopEntry)(?=[,)\s])/g, "");
    });
    const styled = new Function("state", "with (state) {\n" + functions.join("\n") + "\nreturn styledCommand; }")(state);
    return {state, run: (flavour = "Mint") => styled({id: "org.kde.dolphin", runInTerminal: false,
        command: ["dolphin"], execString: "dolphin %u"}, flavour)};
}

test("a themed app starts directly, without a Python helper", () => {
    assert.deepEqual(styledFixture().run(), ["/usr/bin/dolphin", "-stylesheet", "/shell/../apps/styles/Mint.qss"]);
    assert.deepEqual(styledFixture({dark: true}).run(),
        ["/usr/bin/dolphin", "-stylesheet", "/shell/../apps/styles/MintDark.qss"]);
});

test("a themed launch falls back to the original entry when its style or program is not the expected one", () => {
    const missing = styledFixture();
    delete missing.state.files["/shell/../apps/styles/Mint.qss"];
    assert.equal(missing.run(), null);
    assert.equal(styledFixture().run("Unknown"), null);
    const personal = styledFixture();
    personal.state.StandardPaths.findExecutable = () => "file:///home/me/bin/dolphin";
    assert.equal(personal.run(), null);
});

test("metadata-dependent entries use GIO, but ordinary and profiled apps keep their routes", () => {
    for (const code of ["%i", "%c", "%%", "%F", "%u", ""]) {
        const f = fixture();
        let executions = 0;
        const entry = Object.assign(new f.state.DesktopEntry(), {id: "org.Editor", runInTerminal: false,
            command: ["editor"], execString: "editor " + code, execute() { ++executions; }});
        const needsMetadata = ["%i", "%c", "%%"].includes(code);
        if (needsMetadata) f.state.StandardPaths.findExecutable = name => name === "gio" ? "file:///usr/bin/gio" : "";
        f.launch(entry, false, "");
        if (needsMetadata) {
            assert.equal(executions, 0);
            assert.equal(f.state.activeProfile.payload.op, "launch-desktop");
            assert.equal(f.state.activeProfile.payload.terminal, false);
            assert.equal(f.state.activeProfile.payload.desktopFile, undefined);
            f.completeProfile(1, {ok:false, outcomeUnknown:true});
            assert.equal(executions, 0);
            assert.deepEqual(f.state.uncertain, ["org.Editor"]);
        } else assert.equal(executions, 1);
    }
    const f = fixture();
    const app = Object.assign(new f.state.DesktopEntry(), {id:"org.Editor", command:["editor"], execString:"editor %i",
        runInTerminal: false, execute() { this.executed = true; }});
    f.state.StandardPaths.findExecutable = name => name === "editor" ? "file:///usr/bin/editor" : "";
    f.launch(app, false, "");
    assert.equal(app.executed, true, "no GIO: keep the original non-terminal launch");
    app.id = "a";
    app.runInTerminal = true;
    f.state.StandardPaths.findExecutable = () => "";
    f.launch(app, false, "");
    assert.deepEqual(f.state.activeProfile.payload, {op:"launch", appId:"p-a", dark:false});
});

test("desktop location codes use the selected entry without relying on gio or replaying a lost result", () => {
    for (const code of ["%k %U", "--desktop=%k", "%%%k"]) {
        const f = fixture();
        const app = Object.assign(new DesktopEntry(), {id: "org.Editor", runInTerminal: false,
            command: ["editor"], execString: "editor " + code, execute() { assert.fail("direct execution discards %k"); }});
        f.state.desktopFiles["file:///data/applications/org.Editor.desktop"] =
            "[Desktop Entry]\nType=Application\nExec=" + app.execString;
        f.state.StandardPaths.findExecutable = () => "";
        f.launch(app, false, "");
        assert.deepEqual(f.state.activeProfile.payload, {
            op: "launch-desktop", appId: app.id, terminal: false, execFingerprint: f.state.Qt.md5(app.execString)
        });
        f.completeProfile(1, {ok: false, outcomeUnknown: true});
        f.launch(app, false, "");
        assert.deepEqual(f.state.started, [app.id]);
        assert.deepEqual(f.state.uncertain, [app.id]);
    }
});

test("escaped desktop location codes stay literal when gio is missing", () => {
    const f = fixture();
    f.state.StandardPaths.findExecutable = name => name === "editor" ? "file:///usr/bin/editor" : "";
    const app = Object.assign(new DesktopEntry(), {id: "org.Editor", runInTerminal: false,
        command: ["editor", "--literal=%%%%k"], execString: "editor %%k --literal=%%%%k", execute() { this.executed = true; }});
    f.launch(app, false, "");
    assert.equal(app.executed, true);
    assert.deepEqual(f.state.started, []);
});

test("a %k fallback does not replace D-Bus activation or a saved profile", () => {
    const f = fixture();
    const app = Object.assign(new DesktopEntry(), {id: "org.Editor", runInTerminal: false,
        command: ["editor"], execString: "editor %k", execute() { assert.fail("unexpected direct execution"); }});
    const file = "/data/applications/org.Editor.desktop";
    f.state.desktopFiles["file://" + file] =
        "[Desktop Entry]\nType=Application\nDBusActivatable=true\nExec=" + app.execString;
    f.launch(app, false, "");
    assert.equal(f.state.activeProfile.payload.dbus, true);
    assert.equal(f.state.activeProfile.payload.desktopFile, file);
    f.complete();
    app.id = "a";
    f.launch(app, false, "");
    assert.deepEqual(f.state.activeProfile.payload, {op: "launch", appId: "p-a", dark: false});
});

test("same desktop ID cannot queue another launch while active or waiting", () => {
    const f = fixture();
    f.click("a"); f.click("a"); f.click("b"); f.click("b");
    assert.deepEqual(f.state.started, ["p-a"]);
    assert.deepEqual(f.state.queuedProfiles.map(r => r.appId), ["b"]);
    assert.deepEqual(f.state.failed, []);
    f.complete();
    assert.deepEqual(f.state.started, ["p-a", "p-b"]);
    f.complete();
    f.seeWindows(["a"]);
    f.click("a");
    assert.deepEqual(f.state.started, ["p-a", "p-b", "p-a"]);
});

test("expired queued launch is reported and never dispatched", () => {
    const f = fixture();
    f.state.profileTransport.item.available = false;
    f.click("b");
    f.state.setNow(9000);
    f.state.profileTransport.item.available = true;
    f.flushProfiles();
    assert.deepEqual(f.state.started, []);
    assert.deepEqual(f.state.failed, ["b"]);
    assert.deepEqual(f.state.queuedProfiles, []);
    f.click("b");
    assert.deepEqual(f.state.started, ["p-b"]);
});

test("expiry keeps a fresh unrelated request and never cancels an active launch", () => {
    const f = fixture();
    f.click("a"); f.click("b");
    f.state.setNow(8500);
    f.click("c");
    f.state.setNow(9000);
    f.flushProfiles();
    assert.deepEqual(f.state.failed, ["b"]);
    assert.equal(f.state.activeProfile.appId, "a");
    f.complete();
    assert.deepEqual(f.state.started, ["p-a", "p-c"]);
    assert.deepEqual(f.state.queuedProfiles, []);
});

test("case-distinct desktop IDs remain separate and queue order is preserved", () => {
    const f = fixture();
    f.click("a"); f.click("A"); f.click("b");
    f.complete(); f.complete();
    assert.deepEqual(f.state.started, ["p-a", "p-A", "p-b"]);
});

test("transport refusal releases the pending ID for a deliberate retry", () => {
    const f = fixture();
    f.state.accept = false;
    f.click("a");
    assert.deepEqual(f.state.failed, ["a"]);
    assert.equal(f.state.activeProfile, null);
    f.state.accept = true;
    f.click("a");
    assert.deepEqual(f.state.started, ["p-a", "p-a"]);
    assert.equal(f.state.activeProfile.appId, "a");
});

test("a backwards clock jump cannot dispatch an indefinitely delayed click", () => {
    const f = fixture();
    f.state.profileTransport.item.available = false;
    f.click("a");
    f.state.setNow(500);
    f.state.profileTransport.item.available = true;
    f.flushProfiles();
    assert.deepEqual(f.state.started, []);
    assert.deepEqual(f.state.failed, ["a"]);
});

test("unconfirmed launch blocks another request for that app until the helper drains", () => {
    const f = fixture();
    f.click("a");
    f.state.profileTransport.item.available = false;
    f.completeProfile(1, {ok:false, outcomeUnknown:true});
    f.click("a");
    f.click("b");
    assert.deepEqual(f.state.queuedProfiles.map(r => r.appId), ["b"]);
    assert.deepEqual(f.state.uncertain, ["a"]);
    assert.deepEqual(f.state.failed, []);
    f.state.profileTransport.item.available = true;
    f.transportAvailable();
    f.flushProfiles();
    assert.deepEqual(f.state.started, ["p-a", "p-b"]);
    f.completeProfile(2, {ok:true});
    assert.deepEqual(f.state.handedOff, ["b"]);
    f.click("a");
    assert.deepEqual(f.state.started, ["p-a", "p-b", "p-a"]);
});

test("a confirmed failure is distinct from an unknown result and permits a new request", () => {
    const f = fixture();
    f.click("a");
    f.state.profileTransport.item.available = false;
    f.completeProfile(1, {ok:false, message:"not launched"});
    assert.deepEqual(f.state.failed, ["a"]);
    assert.deepEqual(f.state.uncertain, []);
    f.click("a");
    assert.deepEqual(f.state.queuedProfiles.map(r => r.appId), ["a"]);
});

test("a stale result cannot retire a different launch", () => {
    const f = fixture();
    f.click("a");
    f.completeProfile(99, {ok:false, outcomeUnknown:true});
    assert.equal(f.state.activeProfile.appId, "a");
    assert.deepEqual(f.state.uncertain, []);
    assert.deepEqual(f.state.failed, []);
});

function endpoint(root) {
    const client = fixture();
    client.state.sharedLauncher = root;
    root.state.listeners.push(client);
    return client;
}

for (const [kind, execString, command] of [
    ["PATH", "gone-editor --private %U", ["gone-editor", "--private"]],
    ["absolute", '"/home/me/Gone Editor" --private %U', ["/home/me/Gone Editor", "--private"]],
    ["empty", "%u", []]
]) {
    test(`a missing ${kind} command reports only to the initiating output, without dispatch or replay`, () => {
        const root = fixture(), left = endpoint(root), right = endpoint(root);
        const app = Object.assign(new DesktopEntry(), {id: "org.example.Editor", name: "글쓰기",
            execString, command, runInTerminal: false, executions: 0, execute() { ++this.executions; }});
        left.click("a"); // an unrelated helper request must not delay or absorb the failure
        root.state.StandardPaths.findExecutable = () => "";
        right.launch(app, false, "");
        assert.deepEqual(right.state.failed, [app.id]);
        const [[id, name, message]] = right.state.notices;
        assert.deepEqual([id, name], [app.id, app.name]);
        assert.match(message, /실행 파일/);
        assert.doesNotMatch(message, /gone|\/home|--private|%u/i);
        assert.deepEqual(root.state.routed, [[right.state.originId, app.id, app.name, "failed", message]]);
        assert.deepEqual(left.state.notices, []);
        assert.deepEqual(root.state.notices, []);
        assert.equal(root.hasPendingProfile(app.id), false);
        root.complete();
        assert.deepEqual(left.state.handedOff, ["a"]);
        assert.deepEqual(root.state.started, ["p-a"]);
        assert.equal(app.executions, 0);

        // A fresh click after installation must use the already parsed argv, including spaces.
        if (command.length) {
            root.state.StandardPaths.findExecutable = program => program === command[0] ? "file:///installed" : "";
            right.launch(app, false, "");
            assert.equal(app.executions, 1);
            assert.deepEqual(right.state.failed, [app.id]);
        }
    });
}

test("relative programs, wrappers and synthetic actions stay out of the profile queue", () => {
    for (const app of [
        Object.assign(new DesktopEntry(), {execString: "./tool %f", command: ["./tool"], workingDirectory: "/opt/tools"}),
        Object.assign(new DesktopEntry(), {execString: "env MODE=quiet tool", command: ["env", "MODE=quiet", "tool"]}),
        {command: ["not-on-path"]}
    ]) {
        const f = fixture();
        f.state.StandardPaths.findExecutable = name => name === "env" ? "file:///usr/bin/env" : "";
        Object.assign(app, {id: "org.example.Tool", runInTerminal: false, executions: 0, execute() { ++this.executions; }});
        f.launch(app, false, "");
        assert.equal(app.executions, 1);
        assert.equal(f.hasPendingProfile(app.id), false);
        f.state.setNow(f.state.Date.now() + f.state.profileWindowTimeout);
        f.seeWindows([]); // slow or background-only app
        assert.deepEqual(f.state.started, []);
        assert.deepEqual(f.state.notices, []);
        assert.deepEqual(f.state.uncertain, []);
        assert.equal(app.executions, 1);
    }
});

test("two outputs share one queue and only the initiating output receives completion", () => {
    const root = fixture(), left = endpoint(root), right = endpoint(root);
    left.click("a"); right.click("a"); right.click("b"); left.click("b");
    assert.deepEqual(root.state.started, ["p-a"]);
    assert.deepEqual(root.state.queuedProfiles.map(r => r.appId), ["b"]);
    assert.ok(right.hasPendingProfile("a"));
    assert.notEqual(left.state.originId, right.state.originId);
    assert.deepEqual(left.state.started, []);
    assert.deepEqual(right.state.started, []);
    root.complete();
    assert.deepEqual(left.state.handedOff, ["a"]);
    assert.deepEqual(right.state.handedOff, []);
    root.completeProfile(root.state.launchToken, {ok: false, message: "failed"});
    assert.deepEqual(left.state.failed, []);
    assert.deepEqual(right.state.failed, ["b"]);
});

test("expiry, uncertain outcome and queue saturation route to the request owner", () => {
    const root = fixture(), left = endpoint(root), right = endpoint(root);
    left.click("a"); right.click("b");
    root.state.setNow(9000);
    root.expireQueuedProfiles(9000);
    assert.deepEqual(right.state.failed, ["b"]);
    assert.deepEqual(left.state.failed, []);
    root.state.profileTransport.item.available = false;
    root.completeProfile(root.state.launchToken, {ok: false, outcomeUnknown: true});
    right.click("a");
    assert.ok(right.hasPendingProfile("a"));
    assert.deepEqual(root.state.queuedProfiles, []);
    assert.deepEqual(left.state.uncertain, ["a"]);
    assert.deepEqual(right.state.uncertain, []);
    root.state.queuedProfiles = Array.from({length:8}, (_, i) => ({appId: "other" + i, queuedAt:9000}));
    right.click("b");
    assert.deepEqual(right.state.failed, ["b", "b"]);
    assert.deepEqual(left.state.failed, []);
});

test("removing and reattaching an output cannot cancel or inherit an old request", () => {
    const root = fixture(), removed = endpoint(root), other = endpoint(root);
    removed.click("a"); other.click("b");
    root.state.listeners = [other];
    const reattached = endpoint(root);
    reattached.click("a"); // suppressed, does not inherit old ownership
    assert.notEqual(reattached.state.originId, removed.state.originId);
    root.complete(); root.complete();
    assert.deepEqual(root.state.started, ["p-a", "p-b"]);
    assert.deepEqual(other.state.handedOff, ["b"]);
    assert.deepEqual(reattached.state.handedOff, []);
    assert.deepEqual(removed.state.handedOff, []);
    root.seeWindows(["a"]);
    reattached.click("a");
    root.complete();
    assert.deepEqual(reattached.state.handedOff, ["a"]);
});

test("helper success protects first-window observation across outputs without blocking other apps", () => {
    const root = fixture(), left = endpoint(root), right = endpoint(root);
    left.click("a"); root.complete();
    assert.ok(right.hasPendingProfile("a"));
    right.click("a"); right.click("b");
    assert.deepEqual(root.state.started, ["p-a", "p-b"]);
    root.complete();
    root.seeWindows(["a"]);
    assert.equal(right.hasPendingProfile("a"), false);
    right.click("a");
    assert.deepEqual(root.state.started, ["p-a", "p-b", "p-a"]);
});

test("window reservation expires at the exact deadline even before a timer tick", () => {
    const root = fixture(), left = endpoint(root), right = endpoint(root);
    left.click("a"); root.complete();
    root.state.setNow(10999);
    right.click("a");
    assert.deepEqual(root.state.started, ["p-a"]);
    assert.equal(right.profileWindowWaitRemaining("a"), 1);
    root.state.setNow(11000);
    assert.equal(right.hasPendingProfile("a"), false);
    right.click("a");
    assert.deepEqual(root.state.started, ["p-a", "p-a"]);
    assert.deepEqual(root.state.awaitingWindows, []);
});

test("an existing window permits a deliberate new window after helper success", () => {
    const f = fixture();
    f.seeWindows(["a"]);
    f.click("a"); f.complete();
    assert.equal(f.hasPendingProfile("a"), false);
    f.click("a");
    assert.deepEqual(f.state.started, ["p-a", "p-a"]);
});

test("only unambiguous catalog aliases release a reservation", () => {
    const f = fixture();
    f.state.Artwork.AppIcons.entries = {a: null, alias: {id:"a"}};
    f.click("a"); f.complete(); f.click("A"); f.complete();
    f.seeWindows(["a"]);
    assert.ok(f.hasPendingProfile("a"));
    assert.ok(f.hasPendingProfile("A"));
    f.seeWindows(["alias"]);
    assert.equal(f.hasPendingProfile("a"), false);
    assert.ok(f.hasPendingProfile("A"));
    f.seeWindows([]);
    assert.equal(f.hasPendingProfile("a"), false, "closing an observed window cannot resurrect the reservation");
});

test("a backwards clock jump cannot leave a window reservation stuck", () => {
    const f = fixture();
    f.click("a"); f.complete();
    f.state.setNow(500);
    assert.equal(f.hasPendingProfile("a"), false);
    f.click("a");
    assert.deepEqual(f.state.started, ["p-a", "p-a"]);
});

// Connect the real transport and queue functions. Qt's availableChanged and
// callLater delivery are driven explicitly; the Qt suite checks that wiring.
function connectedFixture() {
    const root = fixture(), transport = transportFixture();
    const deferred = [];
    root.state.profileTransport.item = transport.state;
    root.state.Qt.callLater = callback => deferred.push(callback);
    const complete = transport.state.completed;
    transport.state.completed = (token, result) => {
        assert.equal(transport.state.available, false, "completion precedes availability");
        complete(token, result);
        root.completeProfile(token, result);
    };
    const run = transport.state.run;
    transport.state.run = (token, payload) => {
        const accepted = run(token, payload);
        if (accepted) root.state.started.push(payload.appId);
        return accepted;
    };
    function resume() {
        root.transportAvailable();
        while (deferred.length) deferred.shift()();
    }
    return {root, transport, resume};
}

test("missing EOF recovery resumes a different output without replaying the lost launch", () => {
    const {root, transport, resume} = connectedFixture();
    const left = endpoint(root), right = endpoint(root);
    left.click("a"); right.click("b");
    const retired = transport.state.process;
    transport.started(); transport.running(false); transport.exit();
    assert.equal(transport.state.available, false);
    assert.deepEqual(root.state.started, ["p-a"]);
    right.click("a");
    assert.deepEqual(root.state.queuedProfiles.map(r => r.appId), ["b"]);
    assert.ok(transport.recover());
    assert.deepEqual(left.state.uncertain, ["a"]);
    assert.deepEqual(right.state.uncertain, []);
    assert.deepEqual(root.state.started, ["p-a"], "no dispatch inside the completion handler");
    assert.equal(right.hasPendingProfile("a"), true, "reserved until availability is delivered");
    resume();
    assert.notEqual(transport.state.process, retired);
    assert.equal(right.hasPendingProfile("a"), false);
    assert.deepEqual(root.state.started, ["p-a", "p-b"]);
    transport.state.acceptOutput(retired, '{"ok":true}');
    transport.state.acceptExit(retired, 0, 0);
    assert.equal(root.state.activeProfile.appId, "b");
    transport.output('{"ok":true}'); transport.running(false); transport.exit();
    resume();
    assert.deepEqual(right.state.handedOff, ["b"]);
    assert.deepEqual(left.state.handedOff, []);
    assert.deepEqual(root.state.started, ["p-a", "p-b"]);
});

test("timeout and recovery expire old queued requests but preserve fresh requests", () => {
    const {root, transport, resume} = connectedFixture();
    const left = endpoint(root), right = endpoint(root);
    left.click("a"); transport.started();
    root.state.setNow(30000); right.click("b");
    transport.deadline(); transport.running(true);
    assert.deepEqual(left.state.uncertain, ["a"]);
    assert.equal(transport.recover(), false);
    right.click("a");
    assert.deepEqual(root.state.queuedProfiles.map(r => r.appId), ["b"]);
    root.state.setNow(37000); right.click("c");
    root.state.setNow(38000);
    transport.exit(9, 1);
    assert.equal(transport.recover(), false);
    transport.running(false);
    assert.ok(transport.recover());
    resume();
    assert.deepEqual(right.state.failed, ["b"]);
    assert.deepEqual(root.state.started, ["p-a", "p-c"]);
    transport.output('{"ok":true}'); transport.running(false); transport.exit();
    resume();
    assert.deepEqual(right.state.handedOff, ["c"]);
    assert.deepEqual(left.state.uncertain, ["a"]);
    assert.equal(transport.state.results.length, 2);
});

test("DBus-only menu entries use the activation route, never an empty Exec", () => {
    const f = fixture();
    const app = Object.assign(new f.state.DesktopEntry(), {id: "org.example.Activation", name: "Activation",
        runInTerminal: false, command: [], execString: "", execute() { this.executed = true; }});
    f.state.desktopFiles["file:///data/applications/org.example.Activation.desktop"] =
        "[Desktop Entry]\r\nType=Application\r\nDBusActivatable=true\r\n";
    f.launch(app, false, "");
    assert.equal(app.executed, undefined);
    const payload = f.state.activeProfile.payload;
    assert.equal(payload.op, "launch-desktop");
    assert.equal(payload.dbus, true);
    assert.equal(payload.desktopFile, "/data/applications/org.example.Activation.desktop");
    assert.equal(payload.execFingerprint, f.state.Qt.md5(""));
    f.launch(app, false, "");
    assert.deepEqual(f.state.started, [app.id]);
    f.completeProfile(1, {ok:false,outcomeUnknown:true});
    assert.equal(app.executed, undefined);
});

test("DBus routing rejects stale metadata and uses the last key in the main group", () => {
    for (const [body, route] of [
        ["Exec=legacy\nDBusActivatable=true", "activate"],
        ["Exec=changed\nDBusActivatable=true", "reject"],
        ["Exec=legacy\nDBusActivatable=true\nHidden=true", "reject"],
        ["Exec=legacy\nDBusActivatable=true\nDBusActivatable=false", "direct"],
        ["Exec=legacy\n[Desktop Action New]\nDBusActivatable=true", "direct"]
    ]) {
        const f = fixture();
        const app = Object.assign(new f.state.DesktopEntry(), {id:"org.example.Activation", name:"Activation",
            runInTerminal:false, command:["legacy"], execString:"legacy", execute() { this.executed = true; }});
        f.state.desktopFiles["file:///data/applications/org.example.Activation.desktop"] =
            "[Desktop Entry]\nType=Application\n" + body;
        f.launch(app, false, "");
        assert.equal(f.state.activeProfile !== null, route === "activate", body);
        assert.equal(!!app.executed, route === "direct", body);
        assert.deepEqual(f.state.failed, route === "reject" ? [app.id] : [], body);
        if (route !== "activate") continue;
        const g = fixture();
        g.state.desktopFiles = f.state.desktopFiles;
        g.state.StandardPaths.findExecutable = () => "";
        const missing = Object.assign(new g.state.DesktopEntry(), app);
        g.launch(missing, false, "");
        assert.equal(missing.executed, undefined);
        assert.deepEqual(g.state.failed, [app.id]);
    }
});

// One launcher queue and transport, two display endpoints. No flat file
// exists for this desktop ID, and only the D-Bus activation tool is installed.
function activationFixture() {
    const {root, transport, resume} = connectedFixture();
    const left = endpoint(root), right = endpoint(root);
    const app = Object.assign(new left.state.DesktopEntry(), {
        id: "tools-org.example.Viewer", name: "문서 보기", command: ["viewer"], execString: "viewer %U", runInTerminal: false,
        executions: 0, execute() { ++this.executions; }
    });
    const desktopFile = "/data/앱 모음/applications/tools/org.example.Viewer.desktop";
    const selected = {desktopFile, dbus: true, terminal: false, execFingerprint: root.state.Qt.md5(app.execString)};
    root.state.Artwork.AppIcons.desktopSources = {[app.id]: selected};
    root.state.StandardPaths.findExecutable = name => name === "gapplication" ? "file:///usr/bin/gapplication" : "";
    function settle(result) {
        transport.output(JSON.stringify(result));
        transport.running(false);
        transport.exit(result.ok ? 0 : 1);
        resume();
    }
    return {root, left, right, app, selected, transport, resume, settle};
}

test("a missing activation tool reports the app to its owner even with gio and Exec", () => {
    const {root, left, right, app} = activationFixture();
    root.state.StandardPaths.findExecutable = name => name === "gio" ? "file:///usr/bin/gio" : "";
    right.launch(app, false, "");
    assert.deepEqual(right.state.failed, [app.id]);
    assert.deepEqual(left.state.failed, []);
    const [[id, name, message]] = right.state.notices;
    assert.deepEqual([id, name], [app.id, app.name]);
    assert.match(message, /gapplication/);
    assert.equal(app.executions, 0);
    assert.deepEqual(root.state.started, []);
    assert.equal(root.hasPendingProfile(app.id), false);
});

test("a queued activation keeps its selection and reports a stale entry only to its owner", () => {
    const {root, left, right, app, selected, transport, settle} = activationFixture();
    left.click("a");
    transport.started();
    const name = app.name;
    right.launch(app, false, "");
    left.launch(app, false, "");
    root.state.Artwork.AppIcons.desktopSources[app.id] = {
        ...selected, desktopFile: "/system/applications/" + app.id + ".desktop"
    };
    app.name = "바뀐 앱";
    settle({ok: true});
    assert.deepEqual(root.state.started, ["p-a", app.id]);
    assert.deepEqual(JSON.parse(transport.state.process.command[3]), {
        op: "launch-desktop", appId: app.id, dbus: true, terminal: false,
        desktopFile: selected.desktopFile, execFingerprint: root.state.Qt.md5(app.execString)
    });
    transport.started();
    const message = "앱 실행 항목이 바뀌었습니다. 목록을 새로 고쳐 주세요.";
    settle({ok: false, code: "changed-app", message});
    assert.deepEqual(right.state.notices, [[app.id, name, message]]);
    assert.deepEqual(left.state.notices, []);
    assert.deepEqual(left.state.handedOff, ["a"]);
    assert.equal(root.hasPendingProfile(app.id), false);
    assert.deepEqual(root.state.started, ["p-a", app.id]);
    assert.equal(app.executions, 0);
});

test("an uncertain activation never falls back to Exec or replays a duplicate during drain", () => {
    const {root, left, right, app, transport, resume} = activationFixture();
    left.launch(app, false, "");
    transport.started();
    right.launch(app, false, "");
    transport.deadline();
    right.launch(app, false, "");
    assert.equal(root.hasPendingProfile(app.id), true);
    transport.output('{"ok":true}'); // late reply cannot turn a timeout into a second result
    transport.running(false);
    transport.exit();
    resume();
    assert.deepEqual(left.state.uncertain, [app.id]);
    assert.deepEqual(right.state.uncertain, []);
    assert.deepEqual(root.state.routed, [[left.state.originId, app.id, app.name, "unknown", ""]]);
    assert.equal(root.hasPendingProfile(app.id), false);
    assert.deepEqual(root.state.started, [app.id]);
    assert.equal(app.executions, 0);
});

test("accepted D-Bus activation blocks duplicate clicks until its window appears", () => {
    const {root, left, right, app, transport, settle} = activationFixture();
    right.launch(app, false, "");
    transport.started();
    right.launch(app, false, "");
    left.launch(app, false, "");
    settle({ok: true});
    left.launch(app, false, "");
    assert.deepEqual(root.state.started, [app.id]);
    assert.deepEqual(right.state.handedOff, [app.id]);
    assert.deepEqual(left.state.handedOff, []);
    assert.equal(app.executions, 0);
    root.seeWindows([app.id]);
    assert.equal(left.hasPendingProfile(app.id), false);
});

test("an unresolved nested ID cannot run a flat namesake or replay a click after refresh", () => {
    for (const sources of [null, {}]) {
        const {root, left, right, app, selected, resume} = activationFixture();
        const icons = root.state.Artwork.AppIcons;
        icons.desktopSources = sources;
        const flat = "file:///system/applications/" + app.id + ".desktop";
        const paths = root.state.StandardPaths;
        paths.locate = (_, name, option) => {
            if (option === paths.LocateDirectory) return name === "tools" ? "file:///data/앱 모음/applications/tools" : "";
            return name === app.id + ".desktop" ? flat : "";
        };
        root.state.desktopFiles[flat] = "[Desktop Entry]\nType=Application\nExec=" + app.execString;
        left.launch(app, false, "");
        assert.deepEqual(left.state.failed, [app.id]);
        assert.deepEqual(right.state.failed, []);
        if (sources === null) assert.equal(icons.refreshes, 1);
        icons.desktopSources = {[app.id]: selected};
        resume();
        assert.equal(app.executions, 0);
        assert.deepEqual(root.state.started, []);
        right.launch(app, false, ""); // only a new, deliberate click may start it
        assert.deepEqual(root.state.started, [app.id]);
    }
});

test("an unambiguous flat app with a dash still works while the nested catalogue loads", () => {
    const f = fixture();
    const id = "org.example.Viewer-beta";
    const file = "/data/앱 모음/applications/" + id + ".desktop";
    const paths = f.state.StandardPaths;
    paths.locate = (_, name, option) => option !== paths.LocateDirectory && name === id + ".desktop"
        ? "file://" + encodeURI(file) : "";
    f.state.desktopFiles["file://" + file] = "[Desktop Entry]\nType=Application\nDBusActivatable=true\n";
    const app = Object.assign(new f.state.DesktopEntry(), {id, runInTerminal: false, command: [], execString: "",
        execute() { assert.fail("a D-Bus only app has no command"); }});
    f.launch(app, false, "");
    assert.deepEqual(f.state.started, [id]);
    assert.equal(f.state.activeProfile.payload.desktopFile, file);
    assert.deepEqual(f.state.failed, []);
});

test("a stale nested Exec or terminal mode fails before dispatch, not through Exec", () => {
    for (const change of [{execFingerprint: "0".repeat(32)}, {terminal: true}]) {
        const {root, left, right, app, selected} = activationFixture();
        root.state.Artwork.AppIcons.desktopSources[app.id] = {...selected, ...change};
        right.launch(app, false, "");
        assert.deepEqual(right.state.failed, [app.id]);
        assert.deepEqual(left.state.failed, []);
        assert.equal(app.executions, 0);
        assert.deepEqual(root.state.started, []);
    }
});

test("a terminal app without gio forwards the helper error without a direct launch", () => {
    const {root, left, right, app, selected, transport, settle} = activationFixture();
    app.runInTerminal = true;
    root.state.Artwork.AppIcons.desktopSources[app.id] = {...selected, dbus: false, terminal: true};
    left.launch(app, false, "");
    assert.deepEqual(root.state.started, [app.id]);
    const payload = JSON.parse(transport.state.process.command[3]);
    assert.equal(payload.terminal, true);
    assert.equal(payload.desktopFile, undefined);
    transport.started();
    const message = "이 앱을 열려면 기본 실행 도구(gio)가 필요합니다.";
    settle({ok: false, code: "missing-launcher", message});
    assert.deepEqual(left.state.notices, [[app.id, app.name, message]]);
    assert.deepEqual(right.state.notices, []);
    assert.deepEqual(root.state.started, [app.id]);
    assert.equal(app.executions, 0);
});

test("a direct dispatch is shared by exact ID until the platform boundary, without extending it", () => {
    for (const interval of [250, 825]) {
        const root = fixture(), dock = endpoint(root), menu = endpoint(root);
        root.state.Qt.styleHints.mouseDoubleClickInterval = interval;
        const start = root.state.Date.now();
        const app = {id: "org.Editor", execute() {}};
        dock.launch(app, false, ""); // No receipt on a pin.
        assert.equal(menu.hasRecentDispatch(app.id), true);
        assert.equal(menu.hasRecentDispatch("org.editor"), false);
        assert.equal(root.hasPendingProfile(app.id), false);
        root.state.setNow(start + interval - 1);
        menu.launch({id: "org.Other", execute() {}}, false, "");
        assert.equal(dock.hasRecentDispatch(app.id), true);
        root.state.setNow(start + interval);
        assert.equal(menu.hasRecentDispatch(app.id), false);
        assert.equal(dock.hasRecentDispatch("org.Other"), true);
        root.state.setNow(start - 1);
        assert.equal(dock.hasRecentDispatch("org.Other"), false);
        root.state.setNow(start + interval);
        assert.equal(dock.hasRecentDispatch("org.Other"), false);
    }
});

test("direct dispatch is visible to a reentrant receipt and retired by the first mapped window", () => {
    const root = fixture(), dock = endpoint(root), menu = endpoint(root);
    const app = {id: "org.Editor", execute() {}};
    const outcomes = [];
    menu.launchWithResult(app, false, "", kind => outcomes.push([kind, dock.hasRecentDispatch(app.id)]));
    assert.deepEqual(outcomes, [["dispatched", true]]);
    root.state.Artwork.AppIcons.entries.editor = app;
    root.seeWindows(["Editor"]);
    assert.equal(dock.hasRecentDispatch(app.id), false);
    dock.launch(app, false, ""); // deliberate new window while visible
    root.seeWindows([]);
    assert.equal(menu.hasRecentDispatch(app.id), false);
});

test("only a standalone exact observation retires one of two case-distinct direct launches", () => {
    for (const exact of [false, true]) {
        const root = fixture(), dock = endpoint(root), menu = endpoint(root);
        root.state.exactAppIds = exact;
        root.state.Artwork.AppIcons.entries = {"org.editor": null, a: null};
        dock.launch({id:"org.Editor", execute() {}}, false, "");
        menu.launch({id:"org.editor", execute() {}}, false, "");
        dock.click("a");
        root.complete();
        root.seeWindows(["org.Editor", "a"]);
        root.seeWindows([]);
        assert.equal(dock.hasRecentDispatch("org.Editor"), !exact);
        assert.equal(menu.hasRecentDispatch("org.editor"), true);
        assert.equal(dock.hasPendingProfile("a"), true, "ambiguous helper reservations stay protected");
    }
});

test("helper completion never creates a direct dispatch interval", () => {
    for (const result of [{ok:true}, {ok:false}, {ok:false, outcomeUnknown:true}]) {
        const root = fixture(), dock = endpoint(root);
        dock.click("a");
        root.completeProfile(root.state.launchToken, result);
        assert.equal(dock.hasRecentDispatch("a"), false);
        assert.equal(dock.hasPendingProfile("a"), !!(result.ok || result.outcomeUnknown));
    }
});

test("a drawer receipt distinguishes synchronous rejection from unconfirmed detached dispatch", () => {
    const root = fixture(), drawer = endpoint(root);
    const outcomes = [];
    const app = Object.assign(new DesktopEntry(), {id: "org.example.Editor", name: "Editor",
        execString: "editor", command: ["editor"], runInTerminal: false,
        execute() { outcomes.push("execute"); }});
    root.state.StandardPaths.findExecutable = () => "";
    drawer.launchWithResult(app, false, "", kind => outcomes.push(kind));
    assert.deepEqual(outcomes, ["failed"]);
    assert.equal(drawer.hasRecentDispatch(app.id), false);
    root.state.StandardPaths.findExecutable = () => "file:///bin/editor";
    drawer.launchWithResult(app, false, "", kind => outcomes.push(kind));
    assert.deepEqual(outcomes, ["failed", "execute", "dispatched"]);
    assert.deepEqual(drawer.state.handedOff, []);
    assert.deepEqual(drawer.state.failed, [app.id]);
});

test("a suppressed menu click cannot inherit a different output's helper acceptance", () => {
    const root = fixture(), dock = endpoint(root), drawer = endpoint(root);
    const outcomes = [];
    dock.click("a");
    drawer.launchWithResult({id:"a"}, false, "", kind => outcomes.push(kind));
    drawer.launchWithResult({id:"b"}, false, "", kind => outcomes.push(kind));
    assert.deepEqual(outcomes, ["failed"]);
    assert.deepEqual(drawer.state.failed, []); // no new failure notice for a duplicate
    root.complete();
    assert.deepEqual(outcomes, ["failed"]);
    assert.deepEqual(root.state.activeProfile.payload, {op:"launch", appId:"p-b", dark:false});
    root.completeProfile(1, {ok:true}); // stale dock result
    assert.deepEqual(outcomes, ["failed"]);
    root.complete();
    root.complete();
    assert.deepEqual(outcomes, ["failed", "accepted"]);
});

test("failed, expired and unknown helper requests finish once, even if the old worker replies later", () => {
    const root = fixture(), drawer = endpoint(root);
    const outcomes = [];
    const click = id => drawer.launchWithResult({id}, false, "", kind => outcomes.push([id, kind]));
    root.state.accept = false;
    click("a");
    root.state.accept = true;
    click("b"); click("c");
    root.expireQueuedProfiles(9000);
    root.completeProfile(root.state.launchToken, {ok:false, outcomeUnknown:true});
    root.complete();
    assert.deepEqual(outcomes, [["a","failed"], ["c","failed"], ["b","unknown"]]);
});

test("a reentrant or retired drawer receipt cannot stall another output's queue", () => {
    const root = fixture(), drawer = endpoint(root), other = endpoint(root);
    const outcomes = [];
    root.state.console = {warn() { outcomes.push("warn"); }};
    drawer.launchWithResult({id:"a"}, false, "", kind => {
        outcomes.push(kind);
        drawer.launchWithResult({id:"a"}, false, "", result => outcomes.push(result));
        throw new Error("retired");
    });
    other.click("b");
    root.completeProfile(1, {ok:false, message:"no"});
    assert.deepEqual(root.state.started, ["p-a","p-b"]);
    root.complete();
    root.complete();
    assert.deepEqual(other.state.handedOff, ["b"]);
    assert.deepEqual(outcomes, ["failed", "warn", "accepted"]);
});
