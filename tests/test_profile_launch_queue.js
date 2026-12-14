// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const {transportFixture} = require("./app_lab_transport_fixture");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/app-launch/AppLauncher.qml"), "utf8");

// Exercise the exact QML functions with a deterministic clock and the
// transport boundary replaced. Qt signal/timer integration is tested separately.
function fixture() {
    let now = 1000;
    const state = {
        queuedProfiles: [], launchToken: 0, profileBusy: false, activeProfile: null, drainingProfile: null,
        dark: false, sharedLauncher: null, originId: 0, nextOriginId: 0,
        profileQueueTimeout: 8000, profileWindowTimeout: 10000, visibleAppIds: [], awaitingWindows: [], Date: {now: () => now},
        Artwork: {AppIcons: {entries: {}, profiles: {a: "p-a", b: "p-b", c: "p-c", A: "p-A"}}},
        profileTransport: {item: {available: true, run(token, payload) {
            state.started.push(payload.appId);
            return state.accept;
        }}},
        Qt: {callLater() {}, md5: text => require("node:crypto").createHash("md5").update(text).digest("hex")},
        DesktopEntry: function () {},
        desktopFiles: {},
        readFile: url => state.desktopFiles[url] || "",
        StandardPaths: {ApplicationsLocation: 0, findExecutable: () => "file:///usr/bin/gio",
            locate: (_, name) => "file:///data/applications/" + name},
        started: [], failed: [], uncertain: [], handedOff: [], routed: [], listeners: [], accept: true,
        routedProfileResult(...args) {
            state.routed.push(args);
            for (const listener of state.listeners) listener.receiveProfileResult(...args);
        },
        launchFailed(id) { state.failed.push(id); },
        launchOutcomeUnknown(id) { state.uncertain.push(id); },
        profileLaunchAccepted(id) { state.handedOff.push(id); },
        setNow(value) { now = value; }
    };
    const names = ["launch", "launchFor", "desktopEntryKeys", "usesDBusActivation", "registerOrigin", "receiveProfileResult", "notifyProfileResult", "reportProfileResult",
        "flushProfiles", "hasPendingProfile", "expireQueuedProfiles", "completeProfile", "transportAvailable",
        "hasVisibleProfileWindow", "profileWindowWaitRemaining", "pruneWindowWaits"];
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
            execString: "editor " + code, execute() { ++executions; }});
        f.launch(entry, false, "");
        if (["%i", "%c", "%%"].includes(code)) {
            assert.equal(executions, 0);
            assert.equal(f.state.activeProfile.payload.op, "launch-desktop");
            assert.equal(f.state.activeProfile.payload.terminal, false);
            f.completeProfile(1, {ok:false, outcomeUnknown:true});
            assert.equal(executions, 0);
            assert.deepEqual(f.state.uncertain, ["org.Editor"]);
        } else assert.equal(executions, 1);
    }
    const f = fixture();
    const app = Object.assign(new f.state.DesktopEntry(), {id:"org.Editor", execString:"editor %i",
        runInTerminal: false, execute() { this.executed = true; }});
    f.state.StandardPaths.findExecutable = () => "";
    f.launch(app, false, "");
    assert.equal(app.executed, true, "no GIO: keep the original non-terminal launch");
    app.id = "a";
    app.runInTerminal = true;
    f.launch(app, false, "");
    assert.deepEqual(f.state.activeProfile.payload, {op:"launch", appId:"p-a", dark:false});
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
        runInTerminal: false, execString: "", execute() { this.executed = true; }});
    f.state.desktopFiles["file:///data/applications/org.example.Activation.desktop"] =
        "[Desktop Entry]\r\nType=Application\r\nDBusActivatable=true\r\n";
    f.launch(app, false, "");
    assert.equal(app.executed, undefined);
    const payload = f.state.activeProfile.payload;
    assert.equal(payload.op, "launch-desktop");
    assert.equal(payload.dbus, true);
    assert.equal(payload.execFingerprint, f.state.Qt.md5(""));
    f.launch(app, false, "");
    assert.deepEqual(f.state.started, [app.id]);
    f.completeProfile(1, {ok:false,outcomeUnknown:true});
    assert.equal(app.executed, undefined);
});

test("DBus routing uses the main group and leaves stale Exec checks to the helper", () => {
    for (const [body, routed] of [
        ["Exec=legacy\nDBusActivatable=true", true],
        ["Exec=changed\nDBusActivatable=true", true],
        ["Exec=legacy\nDBusActivatable=true\nDBusActivatable=false", false],
        ["Exec=legacy\n[Desktop Action New]\nDBusActivatable=true", false]
    ]) {
        const f = fixture();
        const app = Object.assign(new f.state.DesktopEntry(), {id:"org.example.Activation", name:"Activation",
            runInTerminal:false, execString:"legacy", execute() { this.executed = true; }});
        f.state.desktopFiles["file:///data/applications/org.example.Activation.desktop"] =
            "[Desktop Entry]\nType=Application\n" + body;
        f.launch(app, false, "");
        assert.equal(f.state.activeProfile !== null, routed);
        assert.equal(!!app.executed, !routed);
        if (!routed) continue;
        const g = fixture();
        g.state.desktopFiles = f.state.desktopFiles;
        g.state.StandardPaths.findExecutable = () => "";
        const missing = Object.assign(new g.state.DesktopEntry(), app);
        g.launch(missing, false, "");
        assert.equal(missing.executed, undefined);
        assert.deepEqual(g.state.failed, [app.id]);
    }
});
