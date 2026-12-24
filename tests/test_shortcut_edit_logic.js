// SPDX-License-Identifier: MIT
// The shortcut editor's own rules: which rows of the guide can be edited,
// how a pressed key and the chosen modifiers become a combination, what
// already uses it, the helper's command lines and how its replies are read
// and worded. The helper itself is tests/test_shortcut_settings.py.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const load = require("./qml_js_loader.js");

const logic = load("ShortcutEditLogic.js");
const binds = load("ShortcutBinds.js");
const catalog = load("ShortcutCatalog.js");
const plain = value => JSON.parse(JSON.stringify(value));
const root = path.join(__dirname, "..");
const source = name => fs.readFileSync(path.join(root, name), "utf8");

const script = "/shell/standalone/shortcut_settings.py";
const revision = "ab".repeat(32);
const next = "cd".repeat(32);
const shellBind = (keys, shell) => ({keys, action: "spawn", shell, default: false});
const builtIn = (keys, action) => ({keys, action, default: true});
function profileBinds() {
    return [
        builtIn("Super+Q", "close"), builtIn("Super+Up", "toggle-maximize"), builtIn("Super+M", "minimize"),
        builtIn("Super+Left", "snap-left"), builtIn("Super+Prior", "workspace-previous"),
        shellBind("Super+A", "toggleApps"), shellBind("Super+W", "toggleWindows"),
        shellBind("Alt+Tab", "switcher next"), shellBind("Super+Tab", "switcher next"),
        shellBind("Super+D", "toggleDock"), shellBind("Print", "capture full"),
        shellBind("Super+L", "lockScreen"),
        {keys: "Super+Return", action: "spawn", default: true}
    ];
}
const liveOf = rows => binds.parse(JSON.stringify({ok: true, binds: rows, super_tap: null}));
// What the helper lists for the profile above: every shell key is written in the file.
const profileCommands = ["Alt+tab", "Super+a", "Super+d", "Super+l", "Super+tab", "Super+w", "print"];
function reply(change) {
    return Object.assign({ok: true, editable: true, reason: "", revision: revision, managed: [],
                          spawn_keys: profileCommands, count: 12, limit: 1024, accepted: true,
                          path: "/home/u/.config/marshmallow/compositor.toml"}, change || {});
}
const stateOf = change => logic.state(reply(change));
const groups = live => plain(binds.merge(catalog.groups, catalog.visibleGroups(
    {standalone: true, profileShortcuts: true, profileKeymap: {}, profileBackend: "marshmallow"}), live, catalog.spokenChord));
const entryOf = (live, groupId, id) => groups(live).find(group => group.id === groupId).entries.find(entry => entry.id === id);

test("a pressed key gets the name the compositor reads", () => {
    const cases = [
        [0x41, "A"], [0x5a, "Z"], [0x30, "0"], [0x39, "9"],
        [0x01000030, "F1"], [0x0100003b, "F12"], [0x01000047, "F24"],
        [0x01000012, "Left"], [0x01000013, "Up"], [0x01000014, "Right"], [0x01000015, "Down"],
        [0x01000010, "Home"], [0x01000011, "End"], [0x01000016, "Prior"], [0x01000017, "Next"],
        [0x01000001, "Tab"], [0x01000002, "Tab"], [0x01000004, "Return"], [0x20, "space"],
        [0x01000009, "Print"], [0x01000006, "Insert"], [0x01000007, "Delete"], [0x01000003, "BackSpace"],
        [0x60, "grave"], [0x2d, "minus"], [0x3d, "equal"], [0x5b, "bracketleft"], [0x5d, "bracketright"],
        [0x5c, "backslash"], [0x3b, "semicolon"], [0x27, "apostrophe"], [0x2c, "comma"], [0x2e, "period"], [0x2f, "slash"]
    ];
    for (const [key, name] of cases) {
        assert.equal(logic.keyName(key, false), name, "0x" + key.toString(16));
        // What the guide then shows for it is a key cap of its own.
        assert.ok(binds.caps("Super+" + name), name + " is a spelling the guide reads");
        assert.ok(logic.parts("Super+" + name), name + " is a spelling the helper is given");
    }
    // Escape is how the field is left, so it is never a key to assign.
    assert.equal(logic.keyName(0x01000000, false), "escape");
    // A modifier pressed alone is not a key.
    for (const key of [0x01000020, 0x01000021, 0x01000022, 0x01000023, 0x01000024, 0x01000025, 0x01000053, 0x01001103])
        assert.equal(logic.keyName(key, false), "modifier", "0x" + key.toString(16));
    // The keypad's Enter is a key of its own; its digits depend on Num Lock and are not taken.
    assert.equal(logic.keyName(0x01000005, true), "KP_Enter");
    assert.equal(logic.keyName(0x31, true), "");
    assert.equal(logic.keyName(0x01000005, false), "");
    // Shifted signs, Hangul and anything else unnamed are refused, never guessed.
    for (const key of [0x21, 0x40, 0x7e, 0xac00, 0x01000048, 0x01000061, 0, -1, NaN, "A", null, undefined])
        assert.equal(logic.keyName(key, false), "", String(key));
    assert.match(logic.pressText(""), /영문/);
    assert.equal(logic.pressText("W"), "");
});

test("the chips and the key make one combination in the compositor's order", () => {
    assert.equal(logic.combination({Shift: true, Super: true}, "w"), "Super+Shift+W");
    assert.equal(logic.combination(["Alt", "Ctrl"], "Return"), "Ctrl+Alt+Return");
    assert.equal(logic.combination({}, "F5"), "F5");
    assert.equal(logic.combination({Super: true, Hyper: true, Alt: false}, "space"), "Super+space");
    for (const bad of ["", "a+b", "Super", null, 5]) {
        if (bad === "Super") continue;
        assert.equal(logic.combination({Super: true}, bad), "", String(bad));
    }
    assert.equal(logic.combination(null, "W"), "");
    assert.deepEqual(plain(logic.parts("Super+Shift+S")), {held: ["Super", "Shift"], key: "S"});
    assert.deepEqual(plain(logic.parts("Shift+Super+S")), {held: ["Super", "Shift"], key: "S"});
    assert.deepEqual(plain(logic.parts("Print")), {held: [], key: "Print"});
    for (const bad of ["", "Super+", "super+Q", "Mod4+Q", "Super+Super+Q", "Super+Q+W", "Super + Q", "Super+Q\n",
                       "Super+가", "A".repeat(97), null, 7, ["Super+Q"]])
        assert.equal(logic.parts(bad), null, String(bad));
    assert.equal(logic.identity("Super+Shift+S"), "Super+Shift+s");
    assert.equal(logic.identity("Super+Prior"), "Super+prior");
    assert.equal(logic.identity("Print"), "print");
    assert.equal(logic.identity("nope+Q"), "");
    assert.equal(logic.chordText("Super+Shift+Prior"), "Super + Shift + PgUp");
    assert.equal(logic.chordId("Super+Return"), "super+enter");
});

test("typing and moving keys need Super, Ctrl or Alt, as the helper insists", () => {
    for (const keys of ["Super+W", "Ctrl+Alt+Delete", "Alt+Tab", "Super+Shift+S", "F5", "Shift+F5", "Print",
                        "XF86AudioMute", "Pause"])
        assert.ok(logic.usableAlone(keys), keys);
    for (const keys of ["W", "Shift+W", "Tab", "Shift+Tab", "Return", "space", "Left", "Home", "Delete", "5", "minus", ""])
        assert.ok(!logic.usableAlone(keys), keys);
    const helper = source("companion-shell/standalone/shortcut_settings.py");
    const editor = source("companion-shell/ShortcutEditLogic.js");
    // The same rule, word for word, in both places.
    const theirs = helper.match(/^_ALONE = re\.compile\(r"([^"]+)"\)$/m);
    const ours = editor.match(/^const aloneKeys = \/\^\(([^)]+)\)\$\/;$/m);
    assert.ok(theirs && ours, "both rules are found");
    assert.equal(ours[1], theirs[1]);
    assert.match(helper, /return bool\(held & \{"Super", "Ctrl", "Alt"\}\) or _ALONE\.fullmatch\(key\) is not None/);
    assert.match(helper, /^MODIFIERS = \("Super", "Ctrl", "Alt", "Shift"\)$/m);
    assert.deepEqual(plain(logic.modifierNames), ["Super", "Ctrl", "Alt", "Shift"]);
    assert.deepEqual(plain(logic.modifierNames), plain(binds.modifierNames));
    assert.match(helper, /^_KEY_NAME = re\.compile\(r"\[A-Za-z0-9_\]\{1,64\}"\)$/m);
    assert.match(editor, /^const keyPattern = \/\^\[A-Za-z0-9_\]\{1,64\}\$\/;$/m);
});

test("the helper's reading is kept only when it is whole", () => {
    const seen = stateOf({managed: [{keys: "Super+W", action: "close"}, {keys: "Super+Q", action: "none"}]});
    assert.deepEqual(plain(seen), {editable: true, reason: "", revision: revision,
        managed: [{keys: "Super+W", id: "super+w", action: "close"}, {keys: "Super+Q", id: "super+q", action: "none"}],
        commands: profileCommands, accepted: true});
    assert.ok(logic.editable(seen));
    assert.equal(logic.reasonText(seen), "");
    assert.equal(stateOf({accepted: null}).accepted, null, "no compositor was there to ask");
    assert.ok(logic.editable(stateOf({accepted: null})));
    assert.ok(logic.editable(stateOf({revision: "missing", spawn_keys: []})), "a file that does not exist yet");

    const refused = stateOf({accepted: false});
    assert.ok(!logic.editable(refused), "a file the compositor refuses is not edited");
    assert.match(logic.reasonText(refused), /받아들이지 않는/);
    for (const reason of ["safe-mode", "markers-damaged", "block-damaged", "block-not-last", "config-invalid",
                          "toml-unavailable", "symlink", "unsupported-file", "unsupported-layout"]) {
        const blocked = stateOf({editable: false, reason: reason, revision: reason === "safe-mode" ? "" : revision});
        assert.ok(blocked && !logic.editable(blocked), reason);
        assert.ok(logic.reasonText(blocked).length > 10, reason + " is explained");
        assert.match(logic.reasonText(blocked), /요\.$/);
    }
    assert.equal(logic.reasonText(stateOf({editable: false, reason: ""})), "", "nothing is made up for an unnamed reason");
    assert.equal(logic.reasonText(null), "");
    assert.ok(!logic.editable(null));

    for (const bad of [null, "x", [], {ok: false, error: "x"}, reply({ok: "true"}), reply({editable: "yes"}),
                       reply({reason: 5}), reply({reason: "x".repeat(65)}), reply({revision: "abc"}),
                       reply({revision: ""}), reply({managed: null}), reply({managed: [{keys: "Super+W"}]}),
                       reply({managed: [{keys: "super+w", action: "close"}]}),
                       reply({managed: [{keys: "Super+W", action: "close\n"}]}),
                       reply({spawn_keys: undefined}), reply({spawn_keys: "Super+a"}), reply({spawn_keys: ["Super a"]}),
                       reply({spawn_keys: [5]})])
        assert.equal(logic.state(bad), null, JSON.stringify(bad));
});

test("only the compositor's own bindings can be moved, a shell key only with its command", () => {
    const live = liveOf(profileBinds());
    const seen = stateOf();
    const close = entryOf(live, "window", "close");
    assert.deepEqual(plain(logic.movable("window", close, live, seen)),
        [{keys: "Super+Q", caps: ["Super", "Q"], id: "super+q", action: "close", shell: ""}]);
    const apps = entryOf(live, "global", "apps");
    assert.deepEqual(plain(logic.movable("global", apps, live, seen)).map(chord => chord.keys), ["Super+A"]);
    const next = entryOf(live, "global", "switch-next");
    assert.deepEqual(plain(logic.movable("global", next, live, seen)).map(chord => chord.keys), ["Alt+Tab", "Super+Tab"]);
    assert.deepEqual(plain(logic.movable("global", entryOf(live, "global", "capture-full"), live, seen)).map(chord => chord.keys),
        ["Print"]);

    // A command that is not written in the file (a built-in one) cannot be copied, so its key stays.
    const partly = stateOf({spawn_keys: ["Super+tab"]});
    assert.deepEqual(plain(logic.movable("global", next, live, partly)).map(chord => chord.keys), ["Super+Tab"]);
    assert.deepEqual(plain(logic.movable("global", apps, live, partly)), []);
    assert.deepEqual(plain(logic.movable("window", close, live, partly)).map(chord => chord.keys), ["Super+Q"],
        "an action of the compositor needs no command");
    assert.ok(!logic.rowState("global", apps, catalog.groups, live, partly).editable);

    // A panel's own keys are the shell's, not the compositor's.
    const all = groups(live);
    for (const group of all) {
        if (group.id === "global" || group.id === "window") continue;
        for (const entry of group.entries) {
            assert.deepEqual(plain(logic.movable(group.id, entry, live, seen)), [], group.id + "/" + entry.id);
            assert.ok(!logic.rowState(group.id, entry, catalog.groups, live, seen).editable);
        }
    }
    // An entry of the global group that is not one of the shell's calls is left alone too.
    assert.deepEqual(plain(logic.movable("global", {id: "task-manager", keys: [["Ctrl", "Shift", "Esc"]]}, live, seen)), []);
    // "Super" alone is the compositor's tap setting, not a binding.
    const tapped = binds.parse(JSON.stringify({ok: true, binds: profileBinds(), super_tap: {action: "spawn", shell: "toggleApps"}}));
    assert.deepEqual(plain(logic.movable("global", apps, tapped, seen)).map(chord => chord.keys), ["Super+A"]);

    for (const [live2, seen2] of [[null, seen], [live, null], [{}, seen], [live, {}]])
        assert.deepEqual(plain(logic.movable("window", close, live2, seen2)), []);
    assert.deepEqual(plain(logic.movable("window", null, live, seen)), []);
    assert.deepEqual(plain(logic.rowState("window", close, catalog.groups, live, stateOf({editable: false, reason: "safe-mode"}))),
        {chords: [], reset: [], editable: false});
    assert.deepEqual(plain(logic.rowState("window", close, catalog.groups, null, seen)), {chords: [], reset: [], editable: false});
});

test("a row that the editor changed can be put back", () => {
    // Super+Q was moved to Super+X.
    let rows = profileBinds().filter(row => row.keys !== "Super+Q").concat([{keys: "Super+X", action: "close", default: false}]);
    let live = liveOf(rows);
    let seen = stateOf({managed: [{keys: "Super+X", action: "close"}, {keys: "Super+Q", action: "none"}]});
    const close = entryOf(live, "window", "close");
    assert.deepEqual(plain(logic.resetKeys("window", close, catalog.groups, live, seen)), ["Super+X"]);
    assert.deepEqual(plain(logic.resetKeys("window", entryOf(live, "window", "minimize"), catalog.groups, live, seen)), [],
        "an untouched row has nothing to put back");
    assert.deepEqual(plain(logic.rowState("window", close, catalog.groups, live, seen).chords).map(chord => chord.keys), ["Super+X"]);

    // "앱 보관함" was moved from Super+A to Super+Z: its new key and its old one are both the editor's.
    rows = profileBinds().filter(row => row.keys !== "Super+A").concat([shellBind("Super+Z", "toggleApps")]);
    live = liveOf(rows);
    seen = stateOf({managed: [{keys: "Super+Z", action: "spawn"}, {keys: "Super+A", action: "none"}],
                    spawn_keys: profileCommands.filter(name => name !== "Super+a").concat(["Super+z"])});
    const apps = entryOf(live, "global", "apps");
    assert.deepEqual(plain(logic.resetKeys("global", apps, catalog.groups, live, seen)), ["Super+Z", "Super+A"]);

    // "창 닫기" took Super+D from "앱 바 열기": the dock row has no key, and putting it back undoes the taking.
    rows = profileBinds().filter(row => row.keys !== "Super+Q" && row.keys !== "Super+D")
        .concat([{keys: "Super+D", action: "close", default: false}]);
    live = liveOf(rows);
    seen = stateOf({managed: [{keys: "Super+D", action: "close"}, {keys: "Super+Q", action: "none"}],
                    spawn_keys: profileCommands.filter(name => name !== "Super+d")});
    const dock = entryOf(live, "global", "dock");
    assert.ok(dock.unbound, "the guide says it has no key");
    const offer = logic.rowState("global", dock, catalog.groups, live, seen);
    assert.deepEqual(plain(offer), {chords: [], reset: ["Super+D"], editable: true});
    assert.deepEqual(plain(logic.resetKeys("window", entryOf(live, "window", "close"), catalog.groups, live, seen)), ["Super+D"]);

    // Nothing is offered from a block that is empty or cannot be edited.
    assert.deepEqual(plain(logic.resetKeys("global", dock, catalog.groups, live, stateOf())), []);
    assert.deepEqual(plain(logic.resetKeys("global", dock, catalog.groups, live,
        stateOf({editable: false, reason: "block-damaged", managed: [{keys: "Super+D", action: "close"}]}))), []);
    // One command line holds only so many keys.
    const many = [];
    for (let i = 0; i < 40; i++) many.push({keys: "Super+Ctrl+F" + (i % 24 + 1), action: "none"});
    assert.ok(logic.resetKeys("global", apps, catalog.groups, liveOf(profileBinds()),
        stateOf({managed: [{keys: "Super+A", action: "none"}].concat(many)})).length <= logic.maxResetKeys);
});

test("a combination that already does something else is named", () => {
    const live = liveOf(profileBinds());
    const seen = stateOf();
    const close = logic.movable("window", entryOf(live, "window", "close"), live, seen)[0];
    assert.deepEqual(plain(logic.conflict(catalog.groups, live, close, "Super+M")), {label: "창 최소화", keys: "Super+M"});
    assert.deepEqual(plain(logic.conflict(catalog.groups, live, close, "Super+A")), {label: "앱 보관함 열기", keys: "Super+A"});
    assert.deepEqual(plain(logic.conflict(catalog.groups, live, close, "Super+Return")),
        {label: "다른 프로그램 실행", keys: "Super+Return"});
    assert.equal(logic.conflict(catalog.groups, live, close, "Super+Ctrl+Q"), null, "a free combination");
    assert.equal(logic.conflict(catalog.groups, live, close, "Super+Q"), null, "its own key");
    assert.equal(logic.conflict(catalog.groups, live, close, "nope"), null);
    assert.equal(logic.conflict(catalog.groups, live, null, "Super+M"), null);
    // The other key of the same action is not taken from anything.
    const next = logic.movable("global", entryOf(live, "global", "switch-next"), live, seen);
    assert.equal(logic.conflict(catalog.groups, live, next[0], "Super+Tab"), null);
    assert.deepEqual(plain(logic.conflict(catalog.groups, live, next[0], "Super+W")), {label: "열린 창 보기", keys: "Super+W"});
    // Two different programs are two different things, though both are only "spawn".
    const other = liveOf(profileBinds().concat([{keys: "Super+T", action: "spawn", default: false}]));
    const terminal = {keys: "Super+Return", caps: ["Super", "Enter"], id: "super+enter", action: "spawn", shell: ""};
    assert.deepEqual(plain(logic.conflict(catalog.groups, other, terminal, "Super+T")), {label: "다른 프로그램 실행", keys: "Super+T"});
    assert.equal(logic.conflictText("창 최소화"), "이미 ‘창 최소화’에 쓰이고 있어요. 바꾸면 그 동작은 키가 없어져요.");

    assert.equal(logic.problem(close, ""), "키를 하나 눌러 주세요.");
    assert.equal(logic.problem(close, "Super+Q"), "지금 쓰는 키와 같아요.");
    assert.match(logic.problem(close, "Shift+W"), /Super, Ctrl, Alt 중 하나/);
    assert.equal(logic.problem(close, "Super+W"), "");
    assert.equal(logic.problem(close, "F9"), "");
    assert.equal(logic.problem(null, "Super+W"), "");
});

test("the helper is run with literal arguments and the revision that was read", () => {
    assert.deepEqual(plain(logic.command(script, "get", null, "")), ["python3", "-B", script, "get"]);
    assert.deepEqual(plain(logic.command(script, "move", {from: "Super+Q", to: "Super+W"}, revision)),
        ["python3", "-B", script, "move", "--from", "Super+Q", "--to", "Super+W", "--expected", revision]);
    assert.deepEqual(plain(logic.command(script, "move", {from: "Super+Q", to: "Super+M", takeOver: true}, revision)),
        ["python3", "-B", script, "move", "--from", "Super+Q", "--to", "Super+M", "--take-over", "--expected", revision]);
    assert.deepEqual(plain(logic.command(script, "reset", {keys: ["Super+Z", "Super+A"]}, "missing")),
        ["python3", "-B", script, "reset", "--keys", "Super+Z", "Super+A", "--expected", "missing"]);
    assert.deepEqual(plain(logic.command(script, "reset-all", null, revision)),
        ["python3", "-B", script, "reset-all", "--expected", revision]);
    // Nothing is changed without the revision it was read at, and nothing odd is passed on.
    for (const verb of ["move", "reset", "reset-all"])
        for (const bad of ["", "abc", null, undefined]) assert.equal(logic.command(script, verb, {from: "Super+Q", to: "Super+W",
            keys: ["Super+Q"]}, bad), null, verb);
    for (const request of [null, {}, {from: "Super+Q"}, {from: "Super+Q", to: "Super+Q"}, {from: "Super+Q", to: "super+w"},
                           {from: "--take-over", to: "Super+W"}, {from: "Super+Q", to: "Super+W; rm"},
                           {from: "Super+Q", to: "Super+$(x)"}])
        assert.equal(logic.command(script, "move", request, revision), null, JSON.stringify(request));
    for (const request of [null, {}, {keys: []}, {keys: "Super+Q"}, {keys: ["Super+Q", "--expected"]},
                           {keys: new Array(logic.maxResetKeys + 1).fill("Super+Q")}])
        assert.equal(logic.command(script, "reset", request, revision), null, JSON.stringify(request));
    for (const verb of ["unbind", "set", "", null]) assert.equal(logic.command(script, verb, {keys: ["Super+Q"]}, revision), null);
    for (const bad of ["", null, 5, "a\0b"]) assert.equal(logic.command(bad, "get", null, ""), null);
    // The longest command still fits the helper's own limit on arguments.
    const limit = Number(source("companion-shell/standalone/shortcut_settings.py").match(/^MAX_ARGUMENTS = ([0-9]+)$/m)[1]);
    const longest = logic.command(script, "reset", {keys: new Array(logic.maxResetKeys).fill("Super+Q")}, revision);
    assert.ok(longest.length - 3 <= limit, "arguments after the script: " + (longest.length - 3));
});

test("a change's reply is read whole or not at all", () => {
    const applied = {ok: true, event: "applied", changed: true, reload: "confirmed", displaced: null, revision: next,
                     managed: [{keys: "Super+W", action: "close"}, {keys: "Super+Q", action: "none"}],
                     spawn_keys: ["Super+a"]};
    const outcome = logic.result(applied);
    assert.deepEqual(plain(outcome), {ok: true, changed: true, revision: next,
        managed: [{keys: "Super+W", id: "super+w", action: "close"}, {keys: "Super+Q", id: "super+q", action: "none"}],
        commands: ["Super+a"], displaced: null});
    assert.deepEqual(plain(logic.result(Object.assign({}, applied, {displaced: {keys: "Super+M", action: "minimize"}})).displaced),
        {keys: "Super+M", action: "minimize"});
    assert.deepEqual(plain(logic.merged(stateOf(), outcome)), {editable: true, reason: "", revision: next,
        managed: plain(outcome.managed), commands: ["Super+a"], accepted: true});
    assert.equal(logic.merged(null, outcome), null);
    const before = stateOf();
    assert.equal(logic.merged(before, {ok: false, error: "busy"}), before);

    assert.deepEqual(plain(logic.result({ok: false, event: "failed", error: "conflict"})), {ok: false, error: "conflict", holder: null});
    assert.deepEqual(plain(logic.result({ok: false, event: "failed", error: "key-in-use", holder: {keys: "Super+M", action: "minimize"}})),
        {ok: false, error: "key-in-use", holder: {keys: "Super+M", action: "minimize"}});
    // What the process runner itself reports when the helper never answered.
    for (const code of ["timeout", "process-exit", "invalid-response"])
        assert.deepEqual(plain(logic.result({ok: false, error: code})), {ok: false, error: code, holder: null});
    for (const bad of [null, "x", [], {}, {ok: "yes"}, {ok: false}, {ok: false, error: "Bad Code"}, {ok: false, error: 5},
                       {ok: true}, Object.assign({}, applied, {event: "pending"}), Object.assign({}, applied, {revision: "x"}),
                       Object.assign({}, applied, {managed: [{keys: "bad key", action: "close"}]}),
                       Object.assign({}, applied, {changed: "yes"}), Object.assign({}, applied, {spawn_keys: null})])
        assert.equal(logic.result(bad), null, JSON.stringify(bad));
});

test("every refusal of the helper has plain words", () => {
    const helper = source("companion-shell/standalone/shortcut_settings.py");
    const shared = source("companion-shell/standalone/pointer_settings.py");
    const codes = new Set(["key-in-use"]);
    for (const text of [helper, shared])
        for (const [, code] of text.matchAll(/(?:Refusal|PointerError)\("([a-z-]+)"\)/g)) codes.add(code);
    for (const [, code] of helper.matchAll(/"error": "([a-z-]+)"/g)) codes.add(code);
    assert.ok(codes.size >= 20, "the helper's codes are found: " + codes.size);
    const fallback = logic.failureText("");
    assert.match(fallback, /바꾸지 못했어요/);
    // These never reach the guide as the reason of a failed change, or need no words of their own.
    const unnamed = new Set(["invalid-request", "write-failed", "no-config-home", "invalid-utf8",
                             "confirmation-unavailable", "check-unavailable", "check-timeout"]);
    for (const code of codes) {
        const text = logic.failureText(code);
        assert.ok(typeof text === "string" && text.length > 8, code);
        assert.match(text, /요\.$/, code);
        assert.doesNotMatch(text, /[a-z]{4,}-[a-z]{3,}/, code + " is not shown as a code");
        if (!unnamed.has(code) && !shared.includes('PointerError("' + code + '")'))
            assert.notEqual(text, fallback, code + " has words of its own");
    }
    for (const code of ["conflict", "busy", "config-rejected", "reload-failed", "reload-timeout", "restore-failed",
                        "compositor-unavailable", "safe-mode", "symlink", "unsupported-file", "too-large"])
        assert.notEqual(logic.failureText(code), fallback, code);
    assert.equal(logic.failureText("timeout"), fallback);
    assert.equal(logic.failureText(undefined), fallback);

    assert.equal(logic.successText("move", "창 닫기", "Super+W", true, ""), "‘창 닫기’ 키를 Super + W(으)로 바꿨어요.");
    assert.equal(logic.successText("move", "창 닫기", "Super+M", true, "창 최소화"),
        "‘창 닫기’ 키를 Super + M(으)로 바꿨어요. ‘창 최소화’에는 이제 키가 없어요.");
    assert.equal(logic.successText("reset", "창 닫기", "", true, ""), "‘창 닫기’ 키를 기본값으로 되돌렸어요.");
    assert.equal(logic.successText("reset-all", "", "", true, ""), "모든 단축키를 기본값으로 되돌렸어요.");
    assert.equal(logic.successText("move", "창 닫기", "Super+W", false, ""), "바꿀 것이 없었어요.");
    assert.match(logic.pressHint, /키 하나만/);
});

test("the editor ships with the shell and is offered only where it can work", () => {
    const start = source("companion-shell/start.sh");
    assert.match(start, /ShortcutBinds\.js ShortcutLiveKeys\.qml ShortcutEditLogic\.js ShortcutEditSheet\.qml standalone\/shortcut_settings\.py \\/);
    const guide = source("companion-shell/ShortcutGuide.qml");
    // Nothing is asked of the helper before the compositor's own keys were read in its session.
    assert.match(guide, /readonly property bool editing: liveSource\.supported && liveKeys !== null && Edit\.editable\(editState\)/);
    assert.match(guide, /Quickshell\.shellPath\("standalone\/shortcut_settings\.py"\)/);
    const sheet = source("companion-shell/ShortcutEditSheet.qml");
    assert.match(sheet, /Edit\.pressHint/);
    assert.match(sheet, /Edit\.conflictText\(/);
    // No part of the editor builds a shell command line or logs what it read.
    for (const text of [guide, sheet, source("companion-shell/ShortcutEditLogic.js")])
        assert.doesNotMatch(text, /"sh", "-c"|bash -c|console\.(log|warn|error)/);
});
