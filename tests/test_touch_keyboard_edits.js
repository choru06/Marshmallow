// SPDX-License-Identifier: MIT
// The app keyboard's translation from key presses to helper requests. The
// receiving app owns the text, so a growing Hangul syllable is replaced with
// "BackSpace, then retype"; these checks pin the exact requests.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {test} = require("node:test");
const load = require("./qml_js_loader");

const edits = load("standalone/TouchKeyboardEdits.js");
const plain = value => JSON.parse(JSON.stringify(value));
const edit = (backspaces, text) => ({kind: "edit", backspaces, text});
const key = (name, modifiers) => modifiers ? {kind: "key", name, modifiers} : {kind: "key", name};

// Presses keys in order and returns what would be written to the helper.
function type(keys, state) {
    let current = state || edits.initial();
    const requests = [];
    for (const name of keys) {
        const result = edits.press(current, name);
        current = result.state;
        requests.push(...plain(result.requests));
    }
    return {requests, composing: current.composing};
}
// What an app holds after the requests, starting from `text` with the caret at its end.
function applied(requests, text = "") {
    let value = Array.from(text);
    for (const request of requests) {
        if (request.kind === "edit") {
            value = value.slice(0, Math.max(0, value.length - request.backspaces)).concat(Array.from(request.text));
        } else if (request.name === "BackSpace") value.pop();
        else if (request.name === "space") value.push(" ");
        else if (request.name === "Return") value.push("\n");
    }
    return value.join("");
}

test("jamo grow into a syllable by replacing the composed character", () => {
    const result = type(["ㅎ", "ㅏ", "ㄴ"]);
    assert.deepEqual(result.requests, [edit(0, "ㅎ"), edit(1, "하"), edit(1, "한")]);
    assert.equal(result.composing, "한");
    assert.equal(applied(result.requests), "한");
});

test("a consonant that cannot join starts the next syllable without a backspace", () => {
    const result = type(["ㅎ", "ㅏ", "ㄴ", "ㄱ", "ㅡ", "ㄹ"]);
    assert.deepEqual(result.requests, [edit(0, "ㅎ"), edit(1, "하"), edit(1, "한"),
        edit(0, "ㄱ"), edit(1, "그"), edit(1, "글")]);
    assert.equal(result.composing, "글");
    assert.equal(applied(result.requests), "한글");
});

test("a final consonant moves to the next syllable when a vowel follows", () => {
    const result = type(["ㅎ", "ㅏ", "ㄴ", "ㅏ"]);
    assert.deepEqual(result.requests.slice(3), [edit(1, "하나")]);
    assert.equal(result.composing, "나");
    assert.equal(applied(result.requests), "하나");
});

test("double final consonants join and split around a following vowel", () => {
    const dak = type(["ㄷ", "ㅏ", "ㄹ", "ㄱ"]);
    assert.deepEqual(dak.requests, [edit(0, "ㄷ"), edit(1, "다"), edit(1, "달"), edit(1, "닭")]);
    assert.equal(dak.composing, "닭");
    const split = type(["ㅏ"], {composing: "닭"});
    assert.deepEqual(split.requests, [edit(1, "달가")]);
    assert.equal(split.composing, "가");
    assert.equal(applied(dak.requests.concat(split.requests)), "달가");

    const eops = type(["ㅇ", "ㅓ", "ㅂ", "ㅅ", "ㅇ", "ㅓ"]);
    assert.deepEqual(eops.requests.slice(3), [edit(1, "없"), edit(0, "ㅇ"), edit(1, "어")]);
    assert.equal(applied(eops.requests), "없어");
    const anj = type(["ㅇ", "ㅏ", "ㄴ", "ㅈ", "ㅏ"]);
    assert.deepEqual(anj.requests.slice(3), [edit(1, "앉"), edit(1, "안자")]);
    assert.equal(anj.composing, "자");
});

test("shifted double consonants and compound vowels compose like any jamo", () => {
    const tense = type(["ㄲ", "ㅏ", "ㅆ", "ㅓ"]);
    assert.deepEqual(tense.requests, [edit(0, "ㄲ"), edit(1, "까"), edit(1, "깠"), edit(1, "까써")]);
    const compound = type(["ㄱ", "ㅗ", "ㅏ", "ㄴ"]);
    assert.deepEqual(compound.requests, [edit(0, "ㄱ"), edit(1, "고"), edit(1, "과"), edit(1, "관")]);
    // A consonant that is not a valid final begins a new character.
    const noFinal = type(["ㄱ", "ㅏ", "ㄸ"]);
    assert.deepEqual(noFinal.requests.slice(2), [edit(0, "ㄸ")]);
    assert.equal(noFinal.composing, "ㄸ");
});

test("the shift key never ends a composition", () => {
    const result = type(["ㅇ", "ㅣ", "shift", "ㅆ"]);
    assert.deepEqual(result.requests, [edit(0, "ㅇ"), edit(1, "이"), edit(1, "있")]);
    assert.equal(result.composing, "있");
});

test("delete steps back one jamo while composing", () => {
    const steps = type(["delete", "delete", "delete", "delete"], {composing: "닭"});
    assert.deepEqual(steps.requests, [edit(1, "달"), edit(1, "다"), edit(1, "ㄷ"), key("BackSpace")]);
    assert.equal(steps.composing, "");
    assert.deepEqual(type(["delete"], {composing: "한"}).requests, [edit(1, "하")]);
    assert.deepEqual(type(["delete"], {composing: "과"}).requests, [edit(1, "고")]);
    // The whole edit stays consistent with what the app shows.
    const typed = type(["ㅎ", "ㅏ", "ㄴ", "delete", "ㄹ"]);
    assert.equal(applied(typed.requests), "할");
    assert.equal(typed.composing, "할");
});

test("delete outside a composition is a plain BackSpace", () => {
    assert.deepEqual(type(["delete"]).requests, [key("BackSpace")]);
    const afterCommit = type(["ㅎ", "ㅏ", "space", "delete", "delete"]);
    assert.deepEqual(afterCommit.requests.slice(2), [key("space"), key("BackSpace"), key("BackSpace")]);
    assert.equal(applied(afterCommit.requests), "");
});

test("space, enter, punctuation and digits commit without touching the syllable", () => {
    for (const [name, request] of [["space", key("space")], ["accept", key("Return")],
            [".", edit(0, ".")], ["?", edit(0, "?")], ["7", edit(0, "7")]]) {
        const result = type(["ㅎ", "ㅏ", "ㄴ", name, "ㅏ"]);
        assert.deepEqual(result.requests.slice(3), [request, edit(0, "ㅏ")], name);
        assert.equal(result.composing, "ㅏ", name);
    }
});

test("layout switches and hiding commit and send nothing", () => {
    for (const name of ["language", "symbols", "hide"]) {
        const result = type([name], {composing: "한"});
        assert.deepEqual(result.requests, [], name);
        assert.equal(result.composing, "", name);
    }
    const next = type(["ㅎ", "ㅏ", "language", "ㅏ"]);
    assert.deepEqual(next.requests, [edit(0, "ㅎ"), edit(1, "하"), edit(0, "ㅏ")]);
});

test("navigation and editing keys commit and press one named key", () => {
    const expected = {tab: key("Tab"), escape: key("Escape"), left: key("Left"), right: key("Right"),
        up: key("Up"), down: key("Down"), selectAll: key("a", ["ctrl"]), copy: key("c", ["ctrl"]),
        paste: key("v", ["ctrl"]), undo: key("z", ["ctrl"])};
    for (const [name, request] of Object.entries(expected)) {
        const result = type([name], {composing: "한"});
        assert.deepEqual(result.requests, [request], name);
        assert.equal(result.composing, "", name);
    }
});

test("English letters, shifted capitals and symbols are typed as they are", () => {
    assert.deepEqual(type(["h", "i"]).requests, [edit(0, "h"), edit(0, "i")]);
    assert.deepEqual(type(["shift", "H"]).requests, [edit(0, "H")]);
    assert.deepEqual(type(["\\", "\"", "~", "1"]).requests,
        [edit(0, "\\"), edit(0, "\""), edit(0, "~"), edit(0, "1")]);
    const mixed = type(["ㅎ", "ㅏ", "ㄴ", "a"]);
    assert.deepEqual(mixed.requests.slice(3), [edit(0, "a")]);
    assert.equal(mixed.composing, "");
});

test("unknown keys and damaged state never produce a request", () => {
    for (const name of ["", "nonsense", "ab", null, undefined, 7, {}])
        assert.deepEqual(plain(edits.press({composing: "한"}, name)), {state: {composing: ""}, requests: []});
    for (const state of [null, undefined, {}, {composing: 3}, "한"])
        assert.deepEqual(plain(edits.press(state, "ㅏ")), {state: {composing: "ㅏ"}, requests: [edit(0, "ㅏ")]});
    assert.deepEqual(plain(edits.press({composing: "한"}, "shift")), {state: {composing: "한"}, requests: []});
});

test("every request is one bounded JSON line of the helper protocol", () => {
    const keys = ["ㄷ", "ㅏ", "ㄹ", "ㄱ", "ㅏ", "delete", "space", "accept", "tab", "copy", "A", "\"", "\\"];
    for (const request of type(keys).requests) {
        const line = edits.line(request);
        assert.ok(line.endsWith("\n") && line.indexOf("\n") === line.length - 1, line);
        const parsed = JSON.parse(line);
        assert.deepEqual(parsed, request);
        if (parsed.kind === "edit") {
            assert.ok(Number.isInteger(parsed.backspaces) && parsed.backspaces >= 0 && parsed.backspaces <= 64);
            assert.ok(Array.from(parsed.text).length <= 256);
        } else {
            assert.equal(parsed.kind, "key");
            assert.equal(typeof parsed.name, "string");
        }
    }
    assert.equal(edits.line(edit(1, "한")), '{"kind":"edit","backspaces":1,"text":"한"}\n');
    assert.equal(edits.line(key("c", ["ctrl"])), '{"kind":"key","name":"c","modifiers":["ctrl"]}\n');
    assert.equal(edits.line(key("BackSpace")), '{"kind":"key","name":"BackSpace"}\n');
});

test("helper output is classified without trusting foreign records", () => {
    const record = fields => JSON.stringify({version: 1, kind: "virtual-keyboard", ...fields});
    assert.deepEqual(plain(edits.reply(record({ok: true, ready: true}))), {kind: "ready"});
    assert.deepEqual(plain(edits.reply(record({ok: true}))), {kind: "ok"});
    assert.deepEqual(plain(edits.reply(record({ok: true, id: 4}))), {kind: "ok"});
    assert.deepEqual(plain(edits.reply(record({ok: false, error: "unsupported"}))), {kind: "error", error: "unsupported"});
    assert.deepEqual(plain(edits.reply(record({ok: false}))), {kind: "error", error: "failed"});
    assert.deepEqual(plain(edits.reply(record({ok: false, error: "x".repeat(200)}))), {kind: "error", error: "failed"});
    assert.deepEqual(plain(edits.reply(record({ok: false, error: {text: "private"}}))), {kind: "error", error: "failed"});
    // An older daemon ignores the flag and prints window records instead.
    for (const line of ['{"version":1,"kind":"snapshot","windows":[]}', '{"version":2,"kind":"virtual-keyboard","ok":true,"ready":true}',
            '{"version":1,"kind":"virtual-keyboard"}', '{"version":1,"kind":"virtual-keyboard","ok":"true","ready":true}',
            "ready", "", "[]", "null", "{", record({ok: true, ready: true, pad: "x".repeat(600)}), 7, null, undefined])
        assert.deepEqual(plain(edits.reply(line)), {kind: "foreign"}, String(line).slice(0, 40));
});

test("restarts are few and spaced out", () => {
    const delays = [];
    for (let attempt = 0; edits.retryDelay(attempt) >= 0; attempt++) {
        delays.push(edits.retryDelay(attempt));
        assert.ok(delays.length < 10, "the schedule must end");
    }
    assert.ok(delays.length >= 1 && delays.length <= 4);
    assert.ok(delays[0] >= 1000);
    for (let index = 1; index < delays.length; index++) assert.ok(delays[index] > delays[index - 1]);
    for (const invalid of [-1, 1.5, "0", null, undefined, NaN, Infinity]) assert.equal(edits.retryDelay(invalid), -1);
});

test("the window contract the compositor relies on stays in the host", () => {
    const host = fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/TouchKeyboardHost.qml"), "utf8");
    assert.ok(host.includes('WlrLayershell.namespace: "marshmallow-touch-keyboard"'));
    assert.ok(host.includes("WlrLayershell.layer: WlrLayer.Overlay"));
    // The keyboard must never take keyboard focus, or it would type into itself.
    assert.equal(host.includes("WlrKeyboardFocus.Exclusive"), false);
    assert.equal(host.includes("WlrKeyboardFocus.OnDemand"), false);
    assert.ok(host.split("WlrLayershell.keyboardFocus: WlrKeyboardFocus.None").length - 1 >= 2);
    assert.match(host, /anchors \{ left: true; right: true; bottom: true \}/);
    assert.match(host, /exclusiveZone: [^\n]*\? [^\n]* : 0/);
});

test("the old switch stays readable and no keyboard setting is part of a saved look", () => {
    const schema = load("SettingsSchema.js");
    // The switch from before the mode: true only when the mode is "on".
    assert.equal(schema.normalize({}).touchKeyboardEnabled, false);
    assert.equal(schema.normalize({}).touchKeyboardMode, "auto");
    assert.equal(schema.normalize({touchKeyboardEnabled: true}).touchKeyboardEnabled, true);
    for (const invalid of ["true", 1, null, {}, []])
        assert.equal(schema.normalize({touchKeyboardEnabled: invalid}).touchKeyboardEnabled, false);
    const exported = JSON.parse(schema.exportProfile(schema.normalize({touchKeyboardEnabled: true, touchKeyboardAutoShow: false}))).settings;
    for (const key of ["touchKeyboardEnabled", "touchKeyboardMode", "touchKeyboardAutoShow"]) {
        assert.equal(schema.profileKeys.includes(key), false, key);
        assert.equal(schema.behaviourKeys.includes(key), false, key);
        assert.equal(Object.hasOwn(exported, key), false, key);
    }
});

test("the shell loads the keyboard only in its own session and never when it is switched off", () => {
    const shell = fs.readFileSync(path.join(__dirname, "../companion-shell/shell.qml"), "utf8");
    assert.match(shell, /active: root\.standaloneMode && palette\.settingsLoaded && palette\.touchKeyboardMode !== "off"\s+source: Quickshell\.shellPath\("standalone\/TouchKeyboardHost\.qml"\)/);
    const handler = shell.slice(shell.indexOf('target: "touchKeyboard"'));
    assert.ok(handler.length > 0 && handler.length < shell.length);
    for (const action of ["toggle", "show", "hide"])
        assert.match(handler.slice(0, 900), new RegExp("function " + action + "\\(\\): string \\{[^}]*request\\(\"" + action + "\"\\)"));
    // Every QML and JS file of the keyboard is copied into the installed shell.
    const start = fs.readFileSync(path.join(__dirname, "../companion-shell/start.sh"), "utf8");
    for (const file of ["TouchKeyboard.qml", "TouchHangul.js", "TouchKeyboardEdits.js", "TouchKeyboardState.qml",
                        "TouchKeyboardSheet.qml", "TouchKeyboardHost.qml"])
        assert.ok(start.includes("standalone/" + file), file);
});
