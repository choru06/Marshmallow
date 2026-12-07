// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const ui = path.join(__dirname, "../data/kwin/tabbox/org.marshmallow.switcher/contents/ui");
const raw = fs.readFileSync(path.join(ui, "switcher-motion.js"), "utf8");
const api = new Function(raw.replace(/^\s*\.pragma library\s*$/m, "")
    + "\nreturn {duration,entryOpacity,thumbnailScale,markerScale,profile,curve,entryScale,entryShift,entryShiftX,fadeOpacity,VERSION};")();
const shell = fs.readFileSync(path.join(__dirname, "../companion-shell/shell.qml"), "utf8");
const main = fs.readFileSync(path.join(ui, "main.qml"), "utf8");
const native = fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/NativeSwitcher.qml"), "utf8");
const loadQmlJs = require("./qml_js_loader.js");
const Layout = loadQmlJs("standalone/SwitcherLayout.js");
const Standalone = loadQmlJs("standalone/StandaloneLogic.js");

// An INI mirror as shell.qml writes it, read the way QSettings returns it (strings).
function mirror(values) {
    const base = {version: "1", enabled: "true", reduced: "false", spatial: "true", fade: "true",
                  enter: "340", fadeDuration: "180", select: "120", entryScale: "0.9773", entryY: "12",
                  entryOpacity: "0", scaleCurve: "0.2 1.1 0.3 1 1 1", yCurve: "0.25 1 0.5 1 1 1",
                  fadeCurve: "0.3333 1 0.6667 1 1 1", selectCurve: "0.2 1 0.4 1 1 1"};
    const all = Object.assign(base, values);
    return key => all[key];
}

test("KWin duration respects disabled animations and is capped", () => {
    for (const input of [0, -1, NaN, undefined, Infinity]) assert.equal(api.duration(input, 260), 0);
    assert.equal(api.duration(140, 260), 140);
    assert.equal(api.duration(2000, 260), 260);
});
test("entry and selection paint have exact bounded end states", () => {
    for (const [name, min] of [["entryOpacity", .72], ["thumbnailScale", .965], ["markerScale", .65]]) {
        let last = min;
        for (let i = -100; i <= 200; ++i) {
            const v = api[name](i / 100);
            assert.ok(v >= min - 1e-12 && v <= 1 + 1e-12);
            assert.ok(v >= last - 1e-12);
            last = v;
        }
        assert.equal(api[name](1), 1);
    }
});

test("the mirrored Marshmallow recipe drives every duration, curve and pose", () => {
    const p = api.profile(mirror({}), 100);
    assert.equal(p.source, "marshmallow");
    assert.equal(p.enter, 340);
    assert.equal(p.fadeDuration, 180);
    assert.equal(p.select, 120);
    assert.deepEqual(p.scaleCurve, [0.2, 1.1, 0.3, 1, 1, 1]);
    assert.deepEqual(p.yCurve, [0.25, 1, 0.5, 1, 1, 1]);
    assert.equal(p.entryScale, 0.9773);
    assert.equal(p.entryY, 12);
    // A faster speed in Marshmallow is a shorter KWin entry: no fixed time.
    assert.equal(api.profile(mirror({enter: "170", fadeDuration: "90"}), 100).enter, 170);
    // Entry pose: starts at the recipe, rests exactly at identity.
    assert.equal(api.entryScale(p, 0), 0.9773);
    assert.equal(api.entryScale(p, 1), 1);
    assert.equal(api.entryShift(p, 0, 20), 12);
    assert.equal(api.entryShift(p, 1, 20), 0);
    assert.equal(api.entryShift(p, 0, 5), 5, "the rise stays inside the dialog's shadow room");
    assert.equal(api.fadeOpacity(p, 0), 0);
    assert.equal(api.fadeOpacity(p, 2), 1);
});

test("reduced motion and animations off are honoured from either side", () => {
    const reduced = api.profile(mirror({reduced: "true", enter: "900", fadeDuration: "300"}), 100);
    assert.equal(reduced.spatial, false);
    assert.equal(reduced.enter, 0, "no geometry with reduced motion");
    assert.equal(reduced.entryScale, 1);
    assert.equal(reduced.entryY, 0);
    assert.ok(reduced.fadeDuration <= 120);
    const off = api.profile(mirror({enabled: "false"}), 100);
    assert.deepEqual([off.enter, off.fadeDuration, off.select, off.entryOpacity], [0, 0, 0, 1]);
    // KDE's own "animations off" (shortDuration 0) also wins.
    const kdeOff = api.profile(mirror({}), 0);
    assert.deepEqual([kdeOff.enter, kdeOff.fadeDuration, kdeOff.select], [0, 0, 0]);
    assert.equal(reduced.select, 0);
    const still = api.profile(mirror({spatial: "false"}), 100);
    assert.deepEqual([still.enter, still.entryScale, still.entryY, still.fadeDuration, still.select], [0, 1, 0, 0, 0]);
});

test("without a Marshmallow mirror KDE's short duration is the only clock", () => {
    for (const read of [() => undefined, mirror({version: "99"}), () => { throw new Error("no file"); }]) {
        const p = api.profile(read, 150);
        assert.equal(p.source, "platform");
        assert.deepEqual([p.enter, p.fadeDuration, p.select], [150, 150, 150]);
        assert.equal(p.entryScale, 0.96);
        assert.equal(p.entryY, 6);
        assert.equal(p.spatial, true);
    }
    assert.equal(api.profile(() => undefined, 0).fadeDuration, 0);
});

test("independent horizontal track and legacy pose remain spatial", () => {
    const horizontal = api.profile(mirror({entryX: "18", entryY: "0", xCurve: "0.2 0.8 0.3 1 1 1"}), 100);
    assert.equal(api.entryShiftX(horizontal, 0, 10), 10);
    assert.equal(api.entryShiftX(horizontal, 1, 10), 0);
    assert.equal(horizontal.entryY, 0);
    assert.deepEqual(horizontal.xCurve, [0.2, 0.8, 0.3, 1, 1, 1]);
    const legacy = api.profile(mirror({entryScale: "1", entryY: "0", fadeCurve: "0.2 1.2 0.3 0.5 1 1"}), 100);
    assert.equal(legacy.entryScale, 0.98);
    assert.equal(legacy.entryY, 6);
    assert.deepEqual(legacy.fadeCurve, [1/3, 1, 2/3, 1, 1, 1]);
});

test("damaged mirror values are bounded and never reach the animation", () => {
    const p = api.profile(mirror({enter: "99999", fadeDuration: "-5", select: "abc", entryScale: "0.1",
                                  entryY: "1e9", scaleCurve: "1 2 3", yCurve: "0 0 0 0 0.5 0.5", fadeCurve: "NaN 1 1 1 1 1"}), 100);
    assert.equal(p.enter, 1600);
    assert.equal(p.fadeDuration, 0);
    assert.equal(p.select, 0);
    assert.equal(p.entryScale, 0.7);
    assert.equal(p.entryY, 96);
    for (const name of ["scaleCurve", "yCurve", "fadeCurve"]) assert.deepEqual(p[name], [1 / 3, 1, 2 / 3, 1, 1, 1]);
    assert.equal(api.curve("0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8 0.9 1 1 1", []).length, 12, "timeline curves keep every segment");
});

test("shell.qml writes every key the KWin switcher reads", () => {
    const written = [...shell.matchAll(/"(\w+)=" \+/g)].map(m => m[1]);
    const read = [...raw.matchAll(/get\("(\w+)"\)/g)].map(m => m[1]);
    assert.ok(read.length >= 10);
    for (const key of read) assert.ok(written.includes(key) || shell.includes('"' + key + "=" + api.VERSION + '"'), key);
    assert.match(shell, /"version=1"/);
    assert.equal(api.VERSION, 1);
    assert.match(shell, /marshmallow-touch-motion\.ini/);
    assert.match(main, /marshmallow-touch-motion\.ini/);
    assert.match(shell, /MotionStyle \{ id: switcherMotion; theme: palette; channel: "sheet" \}/);
    assert.match(native, /MotionStyle \{ id: motion; theme: switcher.theme; channel: "sheet" \}/);
});

test("no hardcoded switcher timing remains", () => {
    assert.doesNotMatch(main, /longDuration|Easing\.OutCubic|duration:\s*\d/);
    assert.doesNotMatch(native, /duration:\s*\d|Behavior on reveal|0\.94 \+/);
    assert.match(native, /Shell\.MotionTransition \{/);
});


// Exercise the exact production QML state functions with a minimal state
// fixture. The QML engine and Wayland focus delivery are separate integration
// checks; this harness tests the selection and activation decisions.
function switcherFixture(windows, recent = []) {
    const scope = {
        Layout, Standalone,
        rows: [], recent: recent.slice(), currentIndex: -1, shown: false, presentationRevision: 0,
        holdToCommit: false, ready: true, canActivate: true,
        monitor: {ready: true, windows: windows.slice()},
        emptyClose: {restart() {}, stop() {}},
        panelLoader: {active: false},
        revealPose: {running: false},
        calls: [],
        activateRequested(id) { scope.calls.push(id); },
        get currentRow() { return this.rows[this.currentIndex] || null; }
    };
    const names = ["resetSession", "noteActive", "orderedRows", "sameWindow", "liveWindow",
        "prune", "open", "step", "select", "selectRow", "commit", "hide", "releaseIdlePanel"];
    const functions = names.map(name => {
        const start = native.indexOf("    function " + name + "(");
        assert.ok(start >= 0, name);
        const end = native.indexOf("\n    }", start);
        assert.ok(end > start, name);
        return native.slice(start, end + 6);
    });
    const actions = new Function("scope", "with (scope) {\n" + functions.join("\n")
        + "\nreturn {" + names.join(",") + "}; }")(scope);
    return {scope, ...actions};
}

const firstWindow = {id: "a", appId: "mail", active: true};
const secondWindow = {id: "b", appId: "browser", active: false};
const thirdWindow = {id: "c", appId: "editor", active: false};

test("Alt+Tab keeps MRU order and chooses the first available window if none is active", () => {
    const f = switcherFixture([secondWindow, firstWindow, thirdWindow], ["c", "b"]);
    assert.equal(f.scope.panelLoader.active, false);
    f.open(false, true);
    assert.equal(f.scope.panelLoader.active, true);
    assert.deepEqual(f.scope.rows.map(r => r.id), ["a", "c", "b"]);
    assert.equal(f.scope.currentRow.id, "c");
    f.scope.monitor.windows = [{...firstWindow, active: false}, secondWindow, thirdWindow];
    f.open(false, true);
    assert.equal(f.scope.currentRow.id, "a");
    f.open(true, true);
    assert.equal(f.scope.currentRow.id, "b");
});

test("closing the selected window never activates its neighbor on release", () => {
    const f = switcherFixture([firstWindow, secondWindow, thirdWindow]);
    f.open(false, true);
    const removed = f.scope.currentRow;
    f.scope.monitor.windows = [firstWindow, thirdWindow];
    f.prune();
    assert.equal(f.scope.currentIndex, -1);
    assert.equal(f.selectRow(removed), false);
    assert.equal(f.commit(), "empty");
    assert.deepEqual(f.scope.calls, []);
});

test("after removal only deliberate navigation selects a new target", () => {
    for (const delta of [1, -1]) {
        const f = switcherFixture([firstWindow, secondWindow, thirdWindow]);
        f.open(false, true);
        f.scope.monitor.windows = [firstWindow, thirdWindow];
        f.prune();
        f.step(delta);
        assert.equal(f.scope.currentRow.id, delta === 1 ? "a" : "c");
        assert.equal(f.commit(), "activated");
        assert.deepEqual(f.scope.calls, delta === 1 ? [] : ["c"]);
    }
});

test("commit uses current focus, not the active flag captured when opening", () => {
    const f = switcherFixture([firstWindow, secondWindow]);
    f.open(false, true);
    f.select(0);
    f.scope.monitor.windows = [{...firstWindow, active: false}, {...secondWindow, active: true}];
    assert.equal(f.commit(), "activated");
    assert.deepEqual(f.scope.calls, ["a"]);
    f.open(false, true);
    f.select(f.scope.rows.findIndex(r => r.id === "a"));
    f.scope.monitor.windows = [firstWindow, secondWindow];
    assert.equal(f.commit(), "activated");
    assert.deepEqual(f.scope.calls, ["a"], "no redundant activation");
});

test("stale ids, replaced apps and revoked capability cannot commit", () => {
    for (const replacement of [[], [{...secondWindow, appId:"other"}]]) {
        const f = switcherFixture([firstWindow, secondWindow]);
        f.open(false, true);
        f.scope.monitor.windows = replacement;
        assert.equal(f.commit(), "cancelled");
        assert.deepEqual(f.scope.calls, []);
    }
    const f = switcherFixture([firstWindow, secondWindow]);
    f.open(false, true);
    f.scope.canActivate = false;
    assert.equal(f.commit(), "cancelled");
    assert.deepEqual(f.scope.calls, []);
    f.open(false, true);
    assert.equal(f.scope.rows.length, 0);
});

test("session invalidation clears MRU, cancels the held shortcut and rejects old card objects", () => {
    const f = switcherFixture([firstWindow, secondWindow], ["b"]);
    f.open(false, true);
    const oldCard = f.scope.currentRow;
    f.resetSession();
    assert.deepEqual(f.scope.recent, []);
    assert.equal(f.scope.shown, false);
    assert.equal(f.scope.holdToCommit, false);
    assert.equal(f.commit(), "closed");
    f.open(false, true);
    assert.equal(f.selectRow(oldCard), false);
    assert.equal(f.selectRow({...f.scope.currentRow}), true, "QML may expose a copied modelData object");
    assert.equal(f.commit(), "activated");
    assert.deepEqual(f.scope.calls, ["b"]);
    for (const hook of ["Monitor", "Ready", "SessionEpoch", "CanActivate"])
        assert.match(native, new RegExp("on" + hook + "Changed: [^\\n]*resetSession\\("));
});


test("same-title windows expose their captured location and minimized state without changing MRU", () => {
    const a = {...firstWindow,title:"Blender",output:"DP-1",workspaceRef:"hyprland:1",workspace:1};
    const b = {...secondWindow,title:"Blender",output:"HDMI-A-1",workspaceRef:"hyprland:2",workspace:2,minimized:true};
    const f = switcherFixture([a,b]);
    f.scope.monitor.snapshot = {workspaces:[{id:"hyprland:1",name:"모델링",index:1},{id:"hyprland:2",index:2}]};
    f.open(false,true);
    assert.deepEqual(f.scope.rows.map(r=>r.id),["a","b"]);
    assert.equal(f.scope.rows[0].context,"작업 공간 모델링 · DP-1");
    assert.equal(f.scope.currentRow.context,"최소화 · 작업 공간 2 · HDMI-A-1");
    f.scope.monitor.windows = [a,{...b,output:"DP-1",minimized:false}];
    f.prune();
    assert.equal(f.scope.currentRow.context,"최소화 · 작업 공간 2 · HDMI-A-1");
    assert.equal(f.commit(),"activated");
    assert.deepEqual(f.scope.calls,["b"]);
    f.open(false,true);
    assert.equal(f.scope.currentRow.context,"작업 공간 2 · DP-1");
});


test("idle release preserves MRU and cannot retire an open or exiting switcher", () => {
    const f = switcherFixture([firstWindow, secondWindow, thirdWindow], ["c", "b"]);
    f.open(false, true);
    const recent = f.scope.recent.slice();
    const revision = f.scope.presentationRevision;
    assert.equal(f.releaseIdlePanel(), false);
    f.hide();
    f.scope.revealPose.running = true;
    assert.equal(f.releaseIdlePanel(), false);
    assert.equal(f.scope.rows.length, 3);
    f.scope.revealPose.running = false;
    assert.equal(f.releaseIdlePanel(), true);
    assert.equal(f.scope.panelLoader.active, false);
    assert.deepEqual(f.scope.rows, []);
    assert.equal(f.scope.currentIndex, -1);
    assert.deepEqual(f.scope.recent, recent);
    assert.equal(f.scope.presentationRevision, revision);
    assert.equal(f.releaseIdlePanel(), false);
    f.open(false, true);
    assert.equal(f.scope.panelLoader.active, true);
    assert.equal(f.scope.currentRow.id, "c");
    assert.equal(f.commit(), "activated");
    assert.deepEqual(f.scope.calls, ["c"]);
});
