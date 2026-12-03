/* Exercise the actual KWin script with a deterministic compositor boundary. */
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const root = path.resolve(__dirname, "..");
const source = fs.readFileSync(path.join(root, "companion-shell/pairing/backend/windowpair.js"), "utf8");
const copy = value => JSON.parse(JSON.stringify(value));
const ids = [1, 2, 3].map(n => "00000000-0000-0000-0000-" + String(n).padStart(12, "0"));
const output = {name: "Virtual-1", geometry: {x: 0, y: 0, width: 1200, height: 800}};
const desktop = {id: "desktop-1"};
const area = {x: 0, y: 32, width: 1200, height: 768};
const scope = {output: output.name, desktop: desktop.id, activity: "", screen: output.geometry, area};

function window(index, overrides = {}) {
    let geometry = {x: 30 + index * 320, y: 100, width: 300, height: 200};
    const result = {
        internalId: ids[index], caption: "Window " + index, resourceClass: "fixture",
        normalWindow: true, managed: true, specialWindow: false, dialog: false,
        transient: false, modal: false, popupWindow: false, inputMethod: false,
        skipTaskbar: false, skipSwitcher: false, output, onAllDesktops: false,
        desktops: [desktop], activities: [], fullScreen: false, maximizeMode: 0,
        minimized: false, deleted: false, hidden: false, unresponsive: false,
        move: false, resize: false, tile: null, moveable: true, resizeable: true,
        minSize: {width: 100, height: 100}, maxSize: {width: 10000, height: 10000},
        get frameGeometry() { return geometry; },
        set frameGeometry(value) {
            if (!this.refuseGeometry) geometry = copy(value);
            if (this.afterFrame) this.afterFrame();
        },
        get clientGeometry() { return geometry; }
    };
    return Object.assign(result, overrides);
}

function execute(request, windows, options = {}) {
    const timers = [];
    const replies = [];
    let saved = null;
    function QTimer() {
        this.running = false;
        this.timeout = {connect: callback => { this.callback = callback; }};
        this.start = () => { this.running = true; timers.push(this); };
        this.stop = () => { this.running = false; };
    }
    const sandbox = {
        QTimer, KWin: {MaximizeArea: 1}, console: {warn() {}},
        workspace: Object.assign({
            activeScreen: output, screens: [output], currentActivity: "", currentDesktopForScreen: () => desktop,
            clientArea: () => area, windowList: () => windows
        }, options.workspace || {}),
        callDBus(service, object, iface, method, ...args) {
            if (method === "Take") args[0](JSON.stringify({...request, receiver: ":1.100"}));
            else if (method === "Save") { saved = JSON.parse(args[0]); args[1](options.save !== false); }
            else if (method === "Finish") replies.push(JSON.parse(args[0]));
            else throw new Error("Unexpected method " + method);
        }
    };
    vm.runInNewContext(source, sandbox, {filename: "windowpair.js"});
    for (let tick = 0; tick < 100 && !replies.length; ++tick) {
        for (const timer of timers.slice()) if (timer.running) timer.callback();
    }
    assert.equal(replies.length, 1, "every request must complete exactly once");
    return {reply: replies[0], saved};
}

function paired(windows = [window(0), window(1)]) {
    const originals = windows.map(w => copy(w.frameGeometry));
    const result = execute({action: "pair", ids: ids.slice(0, 2), scope, ratio: "1:1"}, windows);
    assert.equal(result.reply.ok, true);
    return {windows, originals, record: result.saved};
}

let passed = 0;
function test(name, body) {
    body();
    passed++;
    console.log("PASS " + name);
}

test("a hidden zero-size window does not hide healthy choices", () => {
    const broken = window(2, {hidden: true, frameGeometry: {x: 0, y: 0, width: 0, height: 0}});
    const {reply} = execute({action: "list"}, [window(0), window(1), broken]);
    assert.equal(reply.ok, true);
    assert.equal(reply.windows.length, 3);
    assert.deepEqual(reply.windows.map(w => w.eligible), [true, true, false]);
    assert.equal(reply.windows[2].geometry, null);
    assert.deepEqual(reply.windows[2].fits, [false, false]);
});

test("broken size hints affect only their own row", () => {
    const {reply} = execute({action: "list"}, [window(0), window(1, {minSize: null})]);
    assert.equal(reply.ok, true);
    assert.equal(reply.windows[0].eligible, true);
    assert.equal(reply.windows[1].eligible, false);
});

test("listing a surviving window retains its recovery record without moving it", () => {
    const {windows, record} = paired();
    windows[1].deleted = true;
    const before = copy(windows[0].frameGeometry);
    const {reply} = execute({action: "list", active: record}, windows);
    assert.equal(reply.expired, false);
    assert.deepEqual(reply.liveIds, [ids[0]]);
    assert.deepEqual(windows[0].frameGeometry, before);
});

test("explicit restore recovers either surviving window at its original fractional frame", () => {
    for (const survivor of [0, 1]) {
        const windows = [window(0), window(1)];
        windows[survivor].frameGeometry = {x: 17.25, y: 80.5, width: 300.75, height: 210.25};
        const {record, originals} = paired(windows);
        windows[1 - survivor].deleted = true;
        const {reply} = execute({action: "restore", active: record}, windows);
        assert.equal(reply.ok, true);
        assert.deepEqual(windows[survivor].frameGeometry, originals[survivor]);
        assert.equal(record.ids.length, 2, "working subset must not mutate the recovery journal");
    }
});

test("closing a partner during apply preserves the moved survivor for later restore", () => {
    const windows = [window(0), window(1)];
    const before = copy(windows[0].frameGeometry);
    windows[0].afterFrame = () => { windows[1].deleted = true; };
    const {reply, saved} = execute({action: "pair", ids: ids.slice(0, 2), scope, ratio: "1:1"}, windows);
    assert.equal(reply.ok, false);
    assert.equal(reply.code, "closed");
    assert.equal(reply.expired, false);
    assert.notDeepEqual(windows[0].frameGeometry, before);
    windows[0].afterFrame = null;
    assert.equal(execute({action: "restore", active: saved}, windows).reply.ok, true);
    assert.deepEqual(windows[0].frameGeometry, before);
});

test("swap after partner closure preserves recovery and performs no move", () => {
    const {windows, record} = paired();
    windows[0].deleted = true;
    const before = copy(windows[1].frameGeometry);
    const {reply} = execute({action: "swap", active: record}, windows);
    assert.equal(reply.ok, false);
    assert.equal(reply.expired, false);
    assert.deepEqual(reply.liveIds, [ids[1]]);
    assert.deepEqual(windows[1].frameGeometry, before);
});

test("a record expires only after both windows close", () => {
    const {windows, record} = paired();
    windows.forEach(w => { w.deleted = true; });
    assert.equal(execute({action: "list", active: record}, windows).reply.expired, true);
    assert.equal(execute({action: "restore", active: record}, windows).reply.expired, true);
});

test("refused survivor restoration reports failure without discarding recovery", () => {
    const {windows, record} = paired();
    windows[1].deleted = true;
    windows[0].refuseGeometry = true;
    const before = copy(windows[0].frameGeometry);
    const {reply} = execute({action: "restore", active: record}, windows);
    assert.equal(reply.ok, false);
    assert.equal(reply.code, "geometry-refused");
    assert.notEqual(reply.expired, true);
    assert.deepEqual(windows[0].frameGeometry, before);
});

test("a newly observed ratio and its fits are returned together", () => {
    const {windows, record} = paired();
    assert.equal(execute({action: "ratio", active: record, ratio: "1:2"}, windows).reply.ok, true);
    windows[1].minSize = {width: 700, height: 100};
    const {reply} = execute({action: "list", ratio: "1:1", active: record}, windows);
    assert.equal(reply.selectionRatio, "1:2");
    assert.equal(reply.observedLayout.ratio, "1:2");
    assert.deepEqual(reply.windows[1].fits, [false, true]);
});

test("invalid active geometry still exposes the recovery list", () => {
    const {windows, record} = paired();
    windows[1].frameGeometry = {x: 0, y: 0, width: 0, height: 0};
    const {reply} = execute({action: "list", active: record}, windows);
    assert.equal(reply.ok, true);
    assert.equal(reply.expired, false);
    assert.equal(reply.windows[0].eligible, true);
    assert.equal(reply.windows[1].eligible, false);
});

test("the list uses the panel's output, not the one under the pointer", () => {
    const other = {name: "Virtual-2", geometry: {x: 1200, y: 0, width: 1200, height: 800}};
    const otherArea = {x: 1200, y: 32, width: 1200, height: 768};
    const windows = [window(0, {output: other}), window(1, {output: other}), window(2)];
    const workspace = {activeScreen: output, screens: [output, other],
                       clientArea: (_, screen) => screen === other ? otherArea : area};
    const {reply} = execute({action: "list", output: "Virtual-2"}, windows, {workspace});
    assert.equal(reply.ok, true);
    assert.equal(reply.output, "Virtual-2");
    assert.deepEqual(reply.windows.map(w => w.eligible), [true, true, false]);
    // Without a name the active screen is still the fallback.
    assert.deepEqual(execute({action: "list"}, windows, {workspace}).reply.windows.map(w => w.eligible),
                     [false, false, true]);
    const gone = execute({action: "list", output: "HDMI-A-1"}, windows, {workspace}).reply;
    assert.equal(gone.ok, false);
    assert.equal(gone.code, "scope");
    // Later actions follow the recorded output even after the pointer moved elsewhere.
    const record = execute({action: "pair", ids: ids.slice(0, 2), ratio: "1:1",
                            scope: Object.assign({}, scope, {output: "Virtual-2", screen: other.geometry, area: otherArea})},
                           windows, {workspace});
    assert.equal(record.reply.ok, true);
    assert.equal(execute({action: "restore", active: record.saved}, windows, {workspace}).reply.ok, true);
});

test("fractional scaling places both slots on the device-pixel grid", () => {
    // 2560 px at 1.5x: a 1706.67 logical px work area.
    const scaled = {name: "Virtual-1", scale: 1.5, geometry: {x: 0, y: 0, width: 2560 / 1.5, height: 1600 / 1.5}};
    const scaledArea = {x: 0, y: 0, width: 2560 / 1.5, height: 1600 / 1.5};
    const grid = value => Math.round(value * 1.5) / 1.5;
    const windows = [0, 1].map(i => {
        const w = window(i, {output: scaled});
        let frame = {x: grid(30 + i * 320), y: grid(100), width: grid(300), height: grid(200)};
        Object.defineProperty(w, "frameGeometry", {
            get: () => frame, set: value => { frame = {x: grid(value.x), y: grid(value.y),
                                                       width: grid(value.width), height: grid(value.height)}; }});
        Object.defineProperty(w, "clientGeometry", {get: () => frame});
        return w;
    });
    const workspace = {activeScreen: scaled, screens: [scaled], clientArea: () => scaledArea};
    const scaledScope = {output: scaled.name, desktop: desktop.id, activity: "", screen: scaled.geometry,
                         area: scaledArea, scale: 1.5};
    const originals = windows.map(w => copy(w.frameGeometry));
    for (const ratio of ["1:1", "2:1", "1:2"]) {
        const {reply, saved} = execute({action: "pair", ids: ids.slice(0, 2), scope: scaledScope, ratio}, windows, {workspace});
        assert.equal(reply.ok, true, ratio + ": " + reply.message);
        const [left, right] = windows.map(w => w.frameGeometry);
        assert.ok(Math.abs(left.x + left.width - right.x) < 1e-9, "slots must meet without a gap");
        const restored = execute({action: "restore", active: saved}, windows, {workspace}).reply;
        assert.equal(restored.ok, true, restored.message);
        assert.deepEqual(windows.map(w => w.frameGeometry), originals);
    }
});

// Run the real QML session functions at their process boundary. This checks the
// asynchronous refresh contract; native Quickshell signal ordering is separate.
function panelSession() {
    const qml = fs.readFileSync(path.join(root, "companion-shell/PairingPanel.qml"), "utf8");
    const start = qml.indexOf("        function windowById");
    const end = qml.indexOf("\n    }\n\n    Process", start);
    assert.ok(start >= 0 && end > start);
    const state = {windows: [], selected: [], listed: false, canRestore: false, activeWindowCount: 0,
        portrait: false, ratio: "1:1", ratios: ["1:1", "2:1", "1:2"], pending: "", message: "",
        refreshAfterAction: false, completionMessage: "",
        uuid: /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/,
        helper: {running: false, command: []}, refreshTimer: {restart() { state.refreshes++; }}, helperDeadline: {restart() { state.deadlines++; }, stop() { state.deadlineStops++; }},
        outputDrain: {restart() {}, stop() {}, start() {}, running: false}, refreshes: 0, deadlines: 0, deadlineStops: 0};
    state.panel = {capability: true, visible: true, helperPath: "/fixture/pairctl.py",
        get busy() { return state.pending !== "" || state.helper.running || state.refreshAfterAction; }};
    vm.createContext(state);
    vm.runInContext(qml.slice(start, end), state, {filename: "PairingPanel-session.js"});
    return state;
}

test("restore invalidates old slot fits and queues a fresh 1:1 list", () => {
    const s = panelSession();
    s.canRestore = true;
    s.listed = true;
    s.ratio = "2:1";
    s.windows = [{id: ids[0], eligible: true, fits: [true, false]}];
    s.pending = "restore";
    s.finish(JSON.stringify({ok: true, canRestore: false, message: "restored"}), true);
    assert.equal(s.ratio, "1:1");
    assert.equal(s.listed, false);
    assert.equal(s.windows.length, 0);
    assert.equal(s.refreshAfterAction, true);
    assert.equal(s.panel.busy, true);
    s.refreshAfterAction = false;
    s.request("list", s.ratio);
    assert.deepEqual(copy(s.helper.command), ["python3", "/fixture/pairctl.py", "list", "1:1"]);
    s.helper.running = false;
    s.finish(JSON.stringify({ok: true, capability: true, canRestore: false, ratio: "1:1", windows: [
        {id: ids[0], eligible: false, fits: [false, false]}]}), true);
    assert.equal(s.windows[0].eligible, false);
    assert.equal(s.message, "restored");
    assert.equal(s.panel.busy, false);
});

test("a list names the panel's own output; other verbs and bad names do not", () => {
    const s = panelSession();
    s.request("list");
    assert.deepEqual(copy(s.helper.command), ["python3", "/fixture/pairctl.py", "list"], "no name: as before");
    assert.equal(s.deadlines, 1, "every request arms the deadline");
    s.helper.running = false;
    s.finish(JSON.stringify({ok: true, capability: true, canRestore: false, ratio: "1:1", windows: []}), true);
    assert.equal(s.deadlineStops, 1, "and its completion stops it");
    s.panel.outputName = "DP-1";
    s.request("list", "2:1");
    assert.deepEqual(copy(s.helper.command), ["python3", "/fixture/pairctl.py", "--output", "DP-1", "list", "2:1"]);
    s.helper.running = false;
    s.finish(JSON.stringify({ok: true, capability: true, canRestore: true, ratio: "2:1", windows: []}), true);
    s.refreshAfterAction = false;
    s.request("swap");
    assert.deepEqual(copy(s.helper.command), ["python3", "/fixture/pairctl.py", "swap"]);
    s.helper.running = false;
    s.finish(JSON.stringify({ok: true, ratio: "2:1"}), true);
    s.refreshAfterAction = false;
    s.panel.outputName = "--help";
    s.canRestore = false;
    s.request("list");
    assert.deepEqual(copy(s.helper.command), ["python3", "/fixture/pairctl.py", "list"]);
});

test("ratio and swap refresh their eligibility and preserve the action result", () => {
    for (const action of ["pair", "ratio", "swap"]) {
        const s = panelSession();
        s.pending = action;
        s.selected = ids.slice(0, 2);
        s.finish(JSON.stringify({ok: true, ratio: "1:2", liveIds: ids.slice(0, 2)}), true);
        assert.equal(s.refreshAfterAction, true);
        assert.equal(s.activeWindowCount, 2);
        assert.ok(s.completionMessage);
    }
});

test("a one-window recovery keeps its original slot and count", () => {
    const s = panelSession();
    s.pending = "list";
    s.finish(JSON.stringify({ok: true, capability: true, canRestore: true,
        ratio: "1:1", activeIds: ids.slice(0, 2), liveIds: [ids[1]],
        windows: [{id: ids[1], eligible: true, fits: [true, true]}]}), true);
    assert.equal(s.activeWindowCount, 1);
    assert.deepEqual(copy(s.selected), ids.slice(0, 2));
    assert.equal(s.selected.indexOf(ids[1]), 1);
});

console.log(`${passed} pairing recovery checks passed`);
