/* Run the production KWin window-state script against a deterministic compositor stand-in. */
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const root = path.resolve(__dirname, "..");
const source = fs.readFileSync(path.join(root, "companion-shell/window-state/windowstate.js"), "utf8");

function signal() {
    const listeners = [];
    const emit = (...args) => listeners.slice().forEach(listener => listener(...args));
    emit.connect = listener => listeners.push(listener);
    return emit;
}

const signals = ["maximizedChanged", "fullScreenChanged", "minimizedChanged", "desktopsChanged", "activitiesChanged",
                 "outputChanged", "hiddenChanged", "hiddenByShowDesktopChanged", "windowClassChanged", "closed"];

function session(options = {}) {
    const outputs = (options.outputs || ["eDP-1", "HDMI-A-1"]).map(name => ({name}));
    const desktops = [{id: "d1"}, {id: "d2"}];
    const current = {};
    outputs.forEach(output => { current[output.name] = desktops[0]; });
    const timers = [];
    let now = 0;
    const reports = [];
    const list = [];
    const workspace = {
        screens: outputs, currentActivity: "a1", currentDesktop: desktops[0],
        windowList: () => list.slice(),
        windowAdded: signal(), windowRemoved: signal(), currentDesktopChanged: signal(),
        currentActivityChanged: signal(), screensChanged: signal(), desktopsChanged: signal()
    };
    if (options.perOutput !== false)
        workspace.currentDesktopForScreen = output => current[output.name];
    function QTimer() {
        this.interval = 0;
        this.active = false;
        this.timeout = {connect: callback => { this.callback = callback; }};
        this.start = () => { this.active = true; this.deadline = now + this.interval; if (!timers.includes(this)) timers.push(this); };
        this.stop = () => { this.active = false; };
    }
    function window(overrides = {}) {
        const result = {
            normalWindow: true, dialog: false, specialWindow: false, managed: true, deleted: false,
            minimized: false, hidden: false, fullScreen: false, maximizeMode: 0,
            output: outputs[0], onAllDesktops: false, desktops: [desktops[0]], activities: [],
            caption: "never reported"
        };
        signals.forEach(name => { result[name] = signal(); });
        return Object.assign(result, overrides);
    }
    const sandbox = {
        QTimer, workspace, console,
        callDBus(service, object, iface, method, payload) {
            assert.equal(service, "org.marshmallow.WindowState");
            assert.equal(object, "/org/marshmallow/WindowState");
            assert.equal(iface, "org.marshmallow.WindowState.Report1");
            assert.equal(method, "Update");
            assert.ok(!payload.includes("never reported"), "captions never leave KWin");
            reports.push(JSON.parse(payload));
        }
    };
    (options.initial || []).forEach(overrides => list.push(window(overrides)));
    vm.runInNewContext(source, sandbox, {filename: "windowstate.js"});
    const api = {
        outputs, desktops, list, reports, workspace, window,
        last: () => reports[reports.length - 1],
        screen: name => api.last().screens[name],
        // Deliver the settled timer, as KWin's event loop would.
        settle() { timers.filter(timer => timer.active).forEach(timer => { timer.active = false; timer.callback(); }); },
        advance(ms) {
            const end = now + ms;
            while (true) {
                const next = timers.filter(timer => timer.active && timer.deadline <= end)
                    .sort((a, b) => a.deadline - b.deadline)[0];
                if (!next) break;
                now = next.deadline;
                next.active = false;
                next.callback();
            }
            now = end;
        },
        add(overrides) {
            const created = window(overrides);
            list.push(created);
            workspace.windowAdded(created);
            api.settle();
            return created;
        },
        change(target, values, name) {
            Object.assign(target, values);
            target[name]();
            api.settle();
        },
        remove(target) {
            list.splice(list.indexOf(target), 1);
            target.deleted = true;
            workspace.windowRemoved(target);
            api.settle();
        },
        setDesktop(output, desktop) {
            current[output] = desktop;
            workspace.currentDesktop = desktop;
            workspace.currentDesktopChanged();
            api.settle();
        }
    };
    return api;
}

let passed = 0;
function test(name, body) {
    body();
    passed++;
    console.log("PASS " + name);
}

const idle = {maximized: false, fullscreen: false, windows: 0};

test("reports every output at once on load, including windows already maximized", () => {
    const s = session({initial: [{maximizeMode: 3}]});
    assert.equal(s.reports.length, 1);
    assert.deepEqual(s.last().screens, {"eDP-1": {maximized: true, fullscreen: false, windows: 1}, "HDMI-A-1": idle});
});

test("a maximized window behind a focused small window still counts", () => {
    const s = session();
    const big = s.add({maximizeMode: 3});
    s.add({});
    assert.deepEqual(s.screen("eDP-1"), {maximized: true, fullscreen: false, windows: 2});
    s.change(big, {maximizeMode: 0}, "maximizedChanged");
    assert.equal(s.screen("eDP-1").maximized, false);
});

test("only full maximize counts; vertical, horizontal and tiled halves do not", () => {
    const s = session();
    const w = s.add({});
    for (const mode of [1, 2, 0])
        s.change(w, {maximizeMode: mode}, "maximizedChanged"), assert.equal(s.screen("eDP-1").maximized, false);
    s.change(w, {maximizeMode: 3}, "maximizedChanged");
    assert.equal(s.screen("eDP-1").maximized, true);
});

test("minimized, hidden and closed maximized windows stop counting", () => {
    const s = session();
    const w = s.add({maximizeMode: 3});
    s.change(w, {minimized: true}, "minimizedChanged");
    assert.deepEqual(s.screen("eDP-1"), idle);
    s.change(w, {minimized: false}, "minimizedChanged");
    assert.equal(s.screen("eDP-1").maximized, true);
    s.change(w, {hidden: true}, "hiddenChanged");
    assert.equal(s.screen("eDP-1").maximized, false);
    s.change(w, {hidden: false}, "hiddenChanged");
    s.remove(w);
    assert.deepEqual(s.screen("eDP-1"), idle);
});

test("other desktops and activities do not count; all-desktop windows do", () => {
    const s = session();
    const w = s.add({maximizeMode: 3});
    s.change(w, {desktops: [s.desktops[1]]}, "desktopsChanged");
    assert.equal(s.screen("eDP-1").maximized, false);
    s.setDesktop("eDP-1", s.desktops[1]);
    assert.equal(s.screen("eDP-1").maximized, true);
    s.change(w, {onAllDesktops: true, desktops: []}, "desktopsChanged");
    s.setDesktop("eDP-1", s.desktops[0]);
    assert.equal(s.screen("eDP-1").maximized, true);
    s.change(w, {activities: ["a2"]}, "activitiesChanged");
    assert.equal(s.screen("eDP-1").maximized, false);
    s.change(w, {activities: ["a2", "a1"]}, "activitiesChanged");
    assert.equal(s.screen("eDP-1").maximized, true);
});

test("each output follows its own current desktop", () => {
    const s = session();
    s.add({maximizeMode: 3, output: s.outputs[1], desktops: [s.desktops[1]]});
    assert.equal(s.screen("HDMI-A-1").maximized, false);
    s.setDesktop("HDMI-A-1", s.desktops[1]);
    assert.equal(s.screen("HDMI-A-1").maximized, true);
    assert.equal(s.screen("eDP-1").maximized, false);
});

test("without per-output desktops the global current desktop applies", () => {
    const s = session({perOutput: false});
    const w = s.add({maximizeMode: 3, desktops: [s.desktops[1]]});
    assert.equal(s.screen("eDP-1").maximized, false);
    s.setDesktop("eDP-1", s.desktops[1]);
    assert.equal(s.screen("eDP-1").maximized, true);
    assert.ok(w);
});

test("a window moved to another output moves its state", () => {
    const s = session();
    const w = s.add({maximizeMode: 3});
    s.change(w, {output: s.outputs[1]}, "outputChanged");
    assert.deepEqual(s.screen("eDP-1"), idle);
    assert.deepEqual(s.screen("HDMI-A-1"), {maximized: true, fullscreen: false, windows: 1});
});

test("fullscreen and maximized are told apart", () => {
    const s = session();
    const w = s.add({maximizeMode: 3});
    s.change(w, {fullScreen: true}, "fullScreenChanged");
    assert.deepEqual(s.screen("eDP-1"), {maximized: false, fullscreen: true, windows: 1});
    s.add({maximizeMode: 3});
    assert.deepEqual(s.screen("eDP-1"), {maximized: true, fullscreen: true, windows: 2});
});

test("docks, desktops, notifications and layer surfaces are ignored", () => {
    const s = session();
    s.add({specialWindow: true, normalWindow: false, maximizeMode: 3});
    s.add({normalWindow: false, fullScreen: true});
    s.add({managed: false, maximizeMode: 3});
    assert.deepEqual(s.screen("eDP-1"), idle);
    s.add({normalWindow: false, dialog: true, maximizeMode: 3});
    assert.equal(s.screen("eDP-1").maximized, true);
});

test("a burst of changes produces one settled report, and no report when nothing changed", () => {
    const s = session();
    const w = s.add({});
    const before = s.reports.length;
    for (let i = 0; i < 6; ++i) {
        w.maximizeMode = i % 2 === 0 ? 3 : 0;
        w.maximizedChanged();
    }
    s.settle();
    assert.equal(s.reports.length, before, "restored at the end, so the report is unchanged");
    w.maximizeMode = 3;
    w.maximizedChanged();
    w.outputChanged();
    w.desktopsChanged();
    s.settle();
    assert.equal(s.reports.length, before + 1);
    assert.equal(s.screen("eDP-1").maximized, true);
});

test("continuous signals cannot postpone window-state publication", () => {
    const s = session();
    const w = s.add({});
    const before = s.reports.length;
    w.maximizeMode = 3;
    w.maximizedChanged();
    for (let i = 0; i < 3; ++i) {
        s.advance(10);
        w.outputChanged();
    }
    assert.equal(s.reports.length, before);
    s.advance(10);
    assert.equal(s.reports.length, before + 1);
    assert.equal(s.screen("eDP-1").maximized, true);
    w.maximizeMode = 0;
    w.maximizedChanged();
    s.advance(40);
    assert.equal(s.reports.length, before + 2);
    assert.equal(s.screen("eDP-1").maximized, false);
});

test("outputs added later appear in the report", () => {
    const s = session({outputs: ["eDP-1"]});
    s.workspace.screens = s.outputs.concat([{name: "DP-2"}]);
    s.workspace.screensChanged();
    s.settle();
    assert.deepEqual(Object.keys(s.last().screens), ["eDP-1", "DP-2"]);
});

console.log(`${passed} passed`);
