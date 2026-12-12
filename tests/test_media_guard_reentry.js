// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const Queue = require("./qml_js_loader.js")("MediaQueueLogic.js");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/MediaActionGuard.qml"), "utf8");

// Execute the component's actual JavaScript with synchronous property
// notifications. QtTest separately covers real QML binding/signal delivery.
function fixture() {
    const a = {name: "a"}, b = {name: "b"};
    const calls = [];
    const media = {player: a, trackKey: "track-1", playing: false, canToggle: true,
        toggle() { calls.push(this.player.name + ":" + this.trackKey); }};
    const values = {held: false, invalidated: false, pressedSnapshot: null};
    const observers = {};
    const guard = {media, control: {enabled:true, visible:true}, transportCommand: "toggle", seconds: 0};
    for (const [key, value] of Object.entries(values)) {
        Object.defineProperty(guard, key, {get() { return values[key]; }, set(next) {
            if (values[key] === next) return;
            values[key] = next;
            if (observers[key]) observers[key](next);
        }});
    }
    const state = source.match(/^    property var _state: \((.*)\)$/m);
    if (state) guard._state = new Function("return (" + state[1] + ")")();
    Object.defineProperty(guard, "currentSnapshot", {get() {
        return guard.control.enabled && guard.control.visible
            ? Queue.transportSnapshot(media, guard.transportCommand, guard.seconds) : null;
    }});
    const functions = [], names = [];
    const declarations = /^([ ]+)function (\w+)\([^\n]*\) \{/gm;
    for (const match of source.matchAll(declarations)) {
        const [line, indent, name] = match;
        names.push(name);
        const end = line.endsWith("}") ? match.index + line.length : source.indexOf("\n" + indent + "}", match.index);
        // A single-line Connections handler closes on the same line.
        const newline = source.indexOf("\n", match.index);
        functions.push(source.slice(match.index, source.slice(match.index, newline).endsWith("}") ? newline : end + indent.length + 2));
    }
    const changed = source.match(/    onCurrentSnapshotChanged: \{([\s\S]*?)\n    \}/)[1];
    const api = new Function("guard", "Queue", "with(guard){" + functions.join("\n")
        + "\nfunction changed(){" + changed + "}\nreturn {" + names.join(",") + ",changed};}")(guard, Queue);
    Object.assign(guard, api);
    function update(change) { change(); api.changed(); }
    return {a,b,media,guard,api,calls,observers,update};
}

test("a new target observed during click retirement receives no old command", () => {
    const f = fixture();
    f.api.onPressed();
    f.observers.held = held => { if (!held) f.update(() => { f.media.player = f.b; }); };
    f.api.onClicked();
    assert.deepEqual(f.calls, []);
});
test("an A-B-A target during click retirement still invalidates approval", () => {
    const f = fixture();
    f.api.onPressed();
    f.observers.held = held => { if (!held) {
        f.update(() => { f.media.trackKey = "track-2"; });
        f.update(() => { f.media.trackKey = "track-1"; });
    }};
    f.api.onClicked();
    assert.deepEqual(f.calls, []);
});
test("a nested clicked notification cannot dispatch the same activation twice", () => {
    const f = fixture();
    f.api.onPressed();
    f.observers.held = held => { if (!held) f.api.onClicked(); };
    f.api.onClicked();
    assert.deepEqual(f.calls, ["a:track-1"]);
});
test("a replacement press during retirement is preserved and owns its next click", () => {
    const f = fixture();
    f.api.onPressed();
    f.observers.held = held => { if (!held) {
        delete f.observers.held;
        f.update(() => { f.media.player = f.b; });
        f.api.onPressed();
    }};
    f.api.onClicked();
    assert.deepEqual(f.calls, []);
    assert.equal(f.guard.held, true);
    assert.equal(f.guard.pressedSnapshot.player, f.b);
    f.api.onClicked();
    assert.deepEqual(f.calls, ["b:track-1"]);
});
test("an A-B-A target during press publication invalidates the press", () => {
    const f = fixture();
    f.observers.pressedSnapshot = value => { if (value) {
        f.update(() => { f.media.trackKey = "track-2"; });
        f.update(() => { f.media.trackKey = "track-1"; });
    }};
    f.api.onPressed();
    f.api.onClicked();
    assert.deepEqual(f.calls, []);
});
test("cancel reentered during click retirement revokes approval", () => {
    const f = fixture();
    f.api.onPressed();
    f.observers.held = held => { if (!held) f.api.onCanceled(); };
    f.api.onClicked();
    assert.deepEqual(f.calls, []);
});
test("normal mouse and accessibility activation retain one command each", () => {
    const f = fixture();
    f.api.onPressed();
    f.api.onClicked();
    f.api.onClicked();
    assert.deepEqual(f.calls, ["a:track-1", "a:track-1"]);
    assert.equal(f.guard.held, false);
    assert.equal(f.guard.invalidated, false);
    assert.equal(f.guard.pressedSnapshot, null);
});
