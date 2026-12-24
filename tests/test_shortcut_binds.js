// SPDX-License-Identifier: MIT
// The shortcut guide's live keys: reading the Marshmallow compositor's
// `msg binds` reply and laying it over the built-in catalog.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const load = require("./qml_js_loader.js");

const binds = load("ShortcutBinds.js");
const catalog = load("ShortcutCatalog.js");
// Values made inside the module's own context compare by content.
const plain = value => JSON.parse(JSON.stringify(value));
const root = path.join(__dirname, "..");

const shellBind = (keys, shell) => ({keys, action: "spawn", shell, default: false});
const builtIn = (keys, action) => ({keys, action, default: true});
// What a generated Marshmallow login profile binds on top of the defaults.
function profileBinds() {
    return [
        builtIn("Super+Q", "close"), builtIn("Super+Up", "toggle-maximize"), builtIn("Super+F", "toggle-fullscreen"),
        builtIn("Super+M", "minimize"), builtIn("Super+Shift+M", "restore-minimized"),
        builtIn("Super+Left", "snap-left"), builtIn("Super+Right", "snap-right"),
        builtIn("Super+Prior", "workspace-previous"), builtIn("Super+Next", "workspace-next"),
        builtIn("Super+space", "switch-keyboard-layout"),
        builtIn("Super+Alt+equal", "zoom-in"), builtIn("Super+Alt+minus", "zoom-out"), builtIn("Super+Alt+0", "zoom-reset"),
        builtIn("Super+Alt+S", "toggle-screen-reader"), builtIn("Super+Shift+R", "reload-config"),
        builtIn("Super+Shift+E", "confirm-quit"), builtIn("Super+Ctrl+Alt+Escape", "quit"),
        shellBind("Super+A", "toggleApps"), shellBind("Super+W", "toggleWindows"),
        shellBind("Alt+Tab", "switcher next"), shellBind("Super+Tab", "switcher next"),
        shellBind("Alt+Shift+Tab", "switcher previous"), shellBind("Super+Shift+Tab", "switcher previous"),
        shellBind("Super+C", "toggleControls"), shellBind("Super+N", "toggleNotifications"),
        shellBind("Super+I", "toggleIsland"), shellBind("Super+D", "toggleDock"),
        shellBind("Super+Shift+S", "capture region"), shellBind("Print", "capture full"),
        shellBind("Super+L", "lockScreen"), shellBind("Super+E", "openFileManager"),
        shellBind("Super+V", "openClipboard"),
        {keys: "Super+Return", action: "spawn", default: false},
        {keys: "XF86AudioRaiseVolume", action: "spawn", default: true}
    ];
}
const reply = (rows, superTap) => JSON.stringify({ok: true, binds: rows, super_tap: superTap === undefined ? null : superTap});
const context = {standalone: true, profileShortcuts: true, profileKeymap: {}, profileBackend: "marshmallow"};
function guide(rows, superTap, ctx) {
    const live = binds.parse(reply(rows, superTap));
    assert.ok(live, "the reply is read");
    return plain(binds.merge(catalog.groups, catalog.visibleGroups(ctx || context), live, catalog.spokenChord));
}
const group = (groups, id) => groups.find(item => item.id === id);
const entry = (groups, groupId, id) => (group(groups, groupId) || {entries: []}).entries.find(item => item.id === id);
const without = (rows, keys) => rows.filter(row => row.keys !== keys);

test("the client is asked with its own argv and nothing else", () => {
    assert.deepEqual(plain(binds.command("/usr/bin/marshmallow-compositor")), ["/usr/bin/marshmallow-compositor", "msg", "binds"]);
    assert.deepEqual(plain(binds.command("marshmallow-compositor")), ["marshmallow-compositor", "msg", "binds"]);
    for (const bad of ["", null, undefined, 7, ["x"], "a\0b"]) assert.equal(binds.command(bad), null);
});

test("the compositor's key names become the guide's key caps", () => {
    const cases = {
        "Super+Q": ["Super", "Q"], "Super+a": ["Super", "A"], "Super+Shift+S": ["Super", "Shift", "S"],
        "Print": ["PrtSc"], "Super+Return": ["Super", "Enter"], "Super+space": ["Super", "Space"],
        "Alt+Shift+Tab": ["Alt", "Shift", "Tab"], "Super+Left": ["Super", "←"], "Super+Up": ["Super", "↑"],
        "Super+Prior": ["Super", "PgUp"], "Super+Page_Down": ["Super", "PgDn"], "Super+Alt+equal": ["Super", "Alt", "="],
        "Super+Alt+minus": ["Super", "Alt", "-"], "Super+Alt+0": ["Super", "Alt", "0"], "Ctrl+Shift+Escape": ["Ctrl", "Shift", "Esc"],
        "XF86AudioRaiseVolume": ["AudioRaiseVolume"], "Super+F11": ["Super", "F11"], "Super+plus": ["Super", "+"],
        // Written in any order, shown in one.
        "Shift+Super+S": ["Super", "Shift", "S"]
    };
    for (const [keys, caps] of Object.entries(cases)) assert.deepEqual(plain(binds.caps(keys)), caps, keys);
    for (const bad of ["", "+", "Super+", "Hyper+Q", "Super+Super+Q", "Super+\u0007", "x".repeat(200), null, 5, ["Super+Q"]])
        assert.equal(binds.caps(bad), null, String(bad));
});

test("a chord has one spelling whatever order its caps are written in", () => {
    assert.equal(binds.chordId(["Super", "Shift", "S"]), "super+shift+s");
    assert.equal(binds.chordId(["Shift", "Super", "s"]), "super+shift+s");
    assert.equal(binds.chordId(["Esc"]), "esc");
    assert.equal(binds.chordId(["Super"]), "super");
    for (const bad of [[], null, "Super+Q", ["Hyper", "Q"]]) assert.equal(binds.chordId(bad), "");
});

test("only the first line the client printed is the reply", () => {
    assert.equal(binds.replyLine('{"ok":true}\n'), '{"ok":true}');
    assert.equal(binds.replyLine('\n\r\n{"ok":true}\r\nmore\n'), '{"ok":true}');
    for (const empty of ["", "\n\n", null, undefined, 3]) assert.equal(binds.replyLine(empty), "");
});

test("a reply is read into rows, and only what the guide shows is kept", () => {
    const live = plain(binds.parse(reply(profileBinds(), {action: "spawn", shell: "toggleApps"})));
    assert.equal(live.rows.length, profileBinds().length);
    assert.equal(live.skipped, 0);
    assert.deepEqual(live.rows[0],
        {caps: ["Super", "Q"], id: "super+q", keys: "Super+Q", action: "close", shell: "", builtIn: true});
    assert.deepEqual(live.rows.find(row => row.id === "super+a"),
        {caps: ["Super", "A"], id: "super+a", keys: "Super+A", action: "spawn", shell: "toggleApps", builtIn: false});
    // The compositor's own spelling of a key is kept beside its caps, to name the key back to it.
    assert.equal(live.rows.find(row => row.id === "super+pgup").keys, "Super+Prior");
    assert.deepEqual(live.superTap, {shell: "toggleApps"});
    assert.equal(plain(binds.parse(reply(profileBinds()))).superTap, null);
    // A command that is not one of the shell's functions has no name here.
    assert.equal(live.rows.find(row => row.id === "super+enter").shell, "");

    // Nothing else a row carries is copied, whatever a reply holds.
    const extra = plain(binds.parse(reply([{keys: "Super+T", action: "spawn", shell: "toggleApps", command: ["sh", "-c", "secret"],
        title: "private", default: false}])));
    assert.deepEqual(Object.keys(extra.rows[0]).sort(), ["action", "builtIn", "caps", "id", "keys", "shell"]);
    assert.equal(extra.rows[0].keys, "Super+T");
    assert.ok(!JSON.stringify(extra).includes("secret") && !JSON.stringify(extra).includes("private"));
    // `shell` means something only on a command.
    assert.equal(plain(binds.parse(reply([{keys: "Super+Q", action: "close", shell: "toggleApps"}]))).rows[0].shell, "");
    assert.deepEqual(plain(binds.parse(reply([], {action: "close"}))).superTap, {shell: ""});
});

test("a reply that is not the expected one is not used at all", () => {
    const tooMany = [];
    for (let i = 0; i <= binds.maxRows; i++) tooMany.push(builtIn("Super+F" + i, "close"));
    for (const bad of ["", "not json", "[]", "null", "7", '{"ok":false,"error":"unknown request"}', '{"ok":true}',
            '{"ok":true,"binds":{}}', '{"ok":"true","binds":[]}', reply(tooMany), " ".repeat(binds.maxLineLength + 1),
            null, undefined, {ok: true, binds: []}])
        assert.equal(binds.parse(bad), null, String(bad).slice(0, 40));
    assert.deepEqual(plain(binds.parse('{"ok":true,"binds":[]}')), {rows: [], superTap: null, skipped: 0});
});

test("rows the guide cannot show are counted, never guessed", () => {
    const live = plain(binds.parse(reply([
        builtIn("Super+Q", "close"), null, "Super+W", {keys: "Hyper+Q", action: "close"}, {keys: "Super+W"},
        {keys: "Super+E", action: "rm -rf $(x)"}, {keys: "Super+R", action: 3}, {keys: 5, action: "close"},
        // The same key a second time, however it is spelled.
        builtIn("Super+q", "quit"),
        {keys: "Super+Y", action: "spawn", shell: "toggle<b>Apps"}, {keys: "Super+U", action: "spawn", shell: "x".repeat(80)}
    ])));
    assert.deepEqual(live.rows.map(row => row.id), ["super+q", "super+y", "super+u"]);
    assert.equal(live.skipped, 8);
    // A name that is not a plain word is dropped; the key itself is still taken.
    assert.deepEqual(live.rows.slice(1).map(row => row.shell), ["", ""]);
});

test("global actions show the keys the compositor really matches", () => {
    const groups = guide(profileBinds());
    // The profile does not bind a tap on Super alone, so the guide no longer says it does.
    assert.deepEqual(entry(groups, "global", "apps").keys, [["Super", "A"]]);
    assert.deepEqual(entry(groups, "global", "switch-next").keys, [["Alt", "Tab"], ["Super", "Tab"]]);
    assert.deepEqual(entry(groups, "global", "switch-back").keys, [["Alt", "Shift", "Tab"], ["Super", "Shift", "Tab"]]);
    assert.deepEqual(entry(groups, "global", "capture-full").keys, [["PrtSc"]]);
    assert.deepEqual(entry(groups, "global", "clipboard").keys, [["Super", "V"]]);
    assert.equal(binds.issueCount(groups), 0);
    for (const item of group(groups, "global").entries) assert.equal(item.note, undefined, item.id);

    const tapped = guide(profileBinds(), {action: "spawn", shell: "toggleApps"});
    assert.deepEqual(entry(tapped, "global", "apps").keys, [["Super"], ["Super", "A"]]);
    assert.equal(catalog.accessibleName(entry(tapped, "global", "apps")), "앱 보관함 열기, Super 또는 Super + A 키");
});

test("a key the user changed is shown as it is now", () => {
    const rows = without(profileBinds(), "Super+A").concat([shellBind("Super+Ctrl+K", "toggleApps"), shellBind("Super+grave", "toggleApps")]);
    const apps = entry(guide(rows), "global", "apps");
    assert.deepEqual(apps.keys, [["Super", "Ctrl", "K"], ["Super", "`"]]);
    assert.equal(catalog.accessibleName(apps), "앱 보관함 열기, Super + Ctrl + K 또는 Super + ` 키");
    // No more alternatives than a row can hold.
    const many = profileBinds().concat(["1", "2", "3", "4", "5", "6"].map(key => shellBind("Super+Ctrl+" + key, "toggleDock")));
    assert.equal(entry(guide(many), "global", "dock").keys.length, binds.maxChords);
});

test("an action without a key says so, and says what took its key", () => {
    // Super+D now runs something else, and nothing opens the dock.
    const rows = without(profileBinds(), "Super+D").concat([{keys: "Super+D", action: "spawn", default: false}]);
    const groups = guide(rows);
    const dock = entry(groups, "global", "dock");
    assert.deepEqual(dock.keys, []);
    assert.equal(dock.unbound, true);
    assert.equal(dock.note, "지정된 키가 없어요. Super + D 키는 지금 ‘다른 프로그램 실행’에 쓰여요.");
    assert.equal(catalog.accessibleName(dock), "앱 바 열기, 지정된 키가 없어요. Super + D 키는 지금 ‘다른 프로그램 실행’에 쓰여요.");
    assert.equal(binds.issueCount(groups), 1);

    // The key went to another action of the guide, or to the compositor.
    const swapped = without(without(profileBinds(), "Super+D"), "Super+W").concat([shellBind("Super+D", "toggleWindows")]);
    assert.equal(entry(guide(swapped), "global", "dock").note, "지정된 키가 없어요. Super + D 키는 지금 ‘열린 창 보기’에 쓰여요.");
    assert.deepEqual(entry(guide(swapped), "global", "windows").keys, [["Super", "D"]]);
    const builtin = without(profileBinds(), "Super+D").concat([builtIn("Super+D", "toggle-overview")]);
    assert.equal(entry(guide(builtin), "global", "dock").note, "지정된 키가 없어요. Super + D 키는 지금 ‘모든 창 한눈에 보기’에 쓰여요.");
    // The key is simply gone.
    const gone = entry(guide(without(profileBinds(), "Super+D")), "global", "dock");
    assert.equal(gone.note, "지정된 키가 없어요.");
    assert.equal(catalog.accessibleName(gone), "앱 바 열기, 지정된 키가 없어요.");
});

test("a profile entry is listed once it has a key, and not promised before", () => {
    const older = Object.assign({}, context, {profileShortcuts: false});
    assert.equal(entry(plain(catalog.visibleGroups(older)), "global", "files"), undefined, "the catalog hides it");
    assert.deepEqual(entry(guide(profileBinds(), null, older), "global", "files").keys, [["Super", "E"]]);
    const unbound = guide(without(profileBinds(), "Super+E"), null, older);
    assert.equal(entry(unbound, "global", "files"), undefined);
    assert.equal(binds.issueCount(unbound), 0);
    // Where the profile promises it, a missing key is said.
    assert.equal(entry(guide(without(profileBinds(), "Super+E")), "global", "files").unbound, true);
});

test("the compositor's own window keys get a group after the global one", () => {
    const groups = guide(profileBinds());
    assert.deepEqual(groups.map(item => item.id).slice(0, 3), ["global", "window", "sheet"]);
    const windows = group(groups, "window");
    assert.equal(windows.title, "창 관리");
    assert.deepEqual(windows.entries.map(item => item.id), ["close", "toggle-maximize", "toggle-fullscreen", "minimize",
        "restore-minimized", "snap-left", "snap-right", "workspace-previous", "workspace-next", "switch-keyboard-layout",
        "zoom-in", "zoom-out", "zoom-reset", "toggle-screen-reader", "reload-config", "confirm-quit", "quit"]);
    // The profile took Super+Tab and Super+V, so those built-in actions have no key and are not listed.
    assert.equal(entry(groups, "window", "toggle-overview"), undefined);
    assert.equal(entry(groups, "window", "toggle-floating"), undefined);
    assert.deepEqual(entry(groups, "window", "close"), {id: "close", keys: [["Super", "Q"]], label: "창 닫기", needs: "standalone"});
    assert.deepEqual(entry(groups, "window", "snap-left").keys, [["Super", "←"]]);
    assert.deepEqual(entry(groups, "window", "zoom-in").keys, [["Super", "Alt", "="]]);
    assert.equal(catalog.accessibleName(entry(groups, "window", "workspace-next")), "다음 작업 공간으로 이동, Super + Page Down 키");
    // Nothing bound, no group.
    assert.equal(group(guide([shellBind("Super+A", "toggleApps")]), "window"), undefined);
});

test("exit confirmation and immediate exit follow the live actions, not the chord", () => {
    const groups = guide(profileBinds());
    assert.equal(catalog.accessibleName(entry(groups, "window", "confirm-quit")), "세션 종료 확인, Super + Shift + E 키");
    assert.equal(catalog.accessibleName(entry(groups, "window", "quit")), "세션 즉시 종료 (비상용), Super + Ctrl + Alt + Escape 키");
    // A previous compositor or an explicitly configured quit is still immediate.
    const legacy = guide([builtIn("Super+Shift+E", "quit")]);
    assert.equal(entry(legacy, "window", "confirm-quit"), undefined);
    assert.equal(catalog.accessibleName(entry(legacy, "window", "quit")), "세션 즉시 종료 (비상용), Super + Shift + E 키");
});

test("a panel key that a global key takes first carries a warning", () => {
    const rows = profileBinds().concat([{keys: "Escape", action: "spawn", default: false}, builtIn("Alt+Left", "workspace-previous")]);
    const groups = guide(rows);
    const back = entry(groups, "sheet", "back");
    assert.equal(back.shadowed, true);
    assert.deepEqual(back.keys, [["Esc"]], "the panel's own key is still shown");
    assert.equal(back.note, "Esc 키는 전역 단축키 ‘다른 프로그램 실행’에 먼저 쓰여서 여기서는 동작하지 않을 수 있어요.");
    const previous = entry(groups, "sheet", "previous-page");
    assert.equal(previous.note, "Alt + ← 키는 전역 단축키 ‘이전 작업 공간으로 이동’에 먼저 쓰여서 여기서는 동작하지 않을 수 있어요.");
    assert.equal(catalog.accessibleName(previous),
        "이전 화면으로, Alt + 왼쪽 화살표 키. Alt + 왼쪽 화살표 키는 전역 단축키 ‘이전 작업 공간으로 이동’에 먼저 쓰여서 여기서는 동작하지 않을 수 있어요.");
    // Every panel that uses Esc is told, and nothing else is.
    const shadowed = groups.flatMap(item => item.entries.filter(row => row.shadowed).map(row => item.id + "/" + row.id));
    assert.deepEqual(shadowed, ["sheet/back", "sheet/previous-page", "switcher/cancel", "apps/clear", "dock/close",
        "island/collapse", "tools/search-cancel"]);
    assert.equal(binds.issueCount(groups), shadowed.length);
    assert.equal(entry(guide(profileBinds()), "sheet", "back").note, undefined);
});

test("without a reading the built-in list is returned untouched", () => {
    const visible = catalog.visibleGroups(context);
    assert.equal(binds.merge(catalog.groups, visible, null, catalog.spokenChord), visible);
    assert.equal(binds.merge(catalog.groups, visible, undefined), visible);
    assert.equal(binds.merge(null, visible, binds.parse(reply([]))), visible);
    assert.equal(binds.issueCount(null), 0);
    // An empty reading is still a reading: every promised global action is unbound.
    const empty = guide([]);
    assert.ok(group(empty, "global").entries.every(item => item.unbound === true && item.keys.length === 0));
    assert.equal(group(empty, "window"), undefined);
    assert.ok(group(empty, "sheet"), "the shell's own keys stay");
});

test("search finds an action without a key by its name only", () => {
    const groups = guide(without(profileBinds(), "Super+D"));
    const ids = query => Array.from(catalog.filterGroups(groups, query).flatMap(item => item.entries.map(row => item.id + "/" + row.id)));
    assert.deepEqual(ids("앱 바 열기"), ["global/dock"]);
    assert.ok(!ids("Super+D").includes("global/dock"));
    assert.ok(!ids("d").includes("global/dock"));
    assert.deepEqual(ids("세션 종료"), ["window/confirm-quit", "window/quit"]);
    assert.deepEqual(ids("비상"), ["window/quit"]);
    assert.deepEqual(ids("Super+Q"), ["window/close"]);
    assert.equal(catalog.filterGroups(groups, "앱 바 열기")[0].entries[0].note, "지정된 키가 없어요.");
});

test("the shell calls match the generated profile and the catalog", () => {
    const profile = fs.readFileSync(path.join(root, "companion-shell/standalone/session_profile.py"), "utf8");
    const global = catalog.groups.find(item => item.id === "global").entries.map(item => item.id);
    for (const id of Object.keys(binds.shellCalls)) assert.ok(global.includes(id), id + " is a global entry of the catalog");
    const written = [...profile.matchAll(/\("([A-Z])", "([a-z-]+)", "([A-Za-z]+)"\)/g)];
    assert.ok(written.length >= 9, "the profile's shortcut table is found");
    for (const [, , slug, method] of written) assert.equal(binds.shellCalls[slug], method, slug);
    assert.match(profile, /\[\*ipc, "switcher", "previous" if back else "next"\]/);
    assert.equal(binds.shellCalls["switch-next"], "switcher next");
    assert.equal(binds.shellCalls["switch-back"], "switcher previous");
    assert.match(profile, /\[\*capture, "region"\]\), \("Print", \[\*capture, "full"\]\)/);
    assert.equal(binds.shellCalls["capture-region"], "capture region");
    assert.equal(binds.shellCalls["capture-full"], "capture full");
});

test("every listed window action is one the compositor has, with its own label", () => {
    const config = fs.readFileSync(path.join(root, "compositor/src/config.rs"), "utf8");
    const labels = new Set();
    for (const item of binds.windowActions) {
        assert.ok(config.includes('"' + item.action + '" => Action::'), item.action + " is a compositor action");
        assert.ok(item.label.trim().length > 0 && !labels.has(item.label), "label " + item.action);
        labels.add(item.label);
    }
    const ids = catalog.groups.map(item => item.id);
    assert.ok(!ids.includes(binds.windowGroup.id), "the live group does not reuse a catalog group id");
});

// --- 한영 전환 ---------------------------------------------------------------
const hangul = load("HangulInputLogic.js");
// The daemon's `hangul-input status` report as the guide keeps it.
function hangulSeen(state, toggleKeys) {
    const listed = state === "ready" || state === "engine-missing";
    return hangul.status({
        schema: 1, state, framework: "running", installed: true, available: true, canAdd: false,
        configured: listed ? state === "ready" : null,
        group: listed ? "기본" : null,
        ids: listed ? (state === "ready" ? ["keyboard-us", "hangul"] : ["keyboard-us"]) : null,
        toggleKeys
    });
}

test("한영 전환 is a row of its own with the input method's keys", () => {
    const entry = plain(binds.hangulEntry(hangulSeen("ready", ["Control+space", "Hangul", "Alt_R"])));
    assert.deepEqual(entry.keys, [["Ctrl", "Space"], ["한/영"], ["오른쪽 Alt"]]);
    assert.equal(entry.id, "hangul-toggle");
    assert.equal(entry.label, "한영 전환");
    assert.equal(entry.needs, "standalone");
    assert.match(entry.note, /입력기\(Fcitx5\)가 받는 키예요/);
    assert.match(entry.note, /자판 배열 바꾸기/, "the row says how it differs from the layout switch");
    assert.equal(entry.spokenNote, entry.note);
    assert.equal(catalog.accessibleName(entry),
        "한영 전환, Ctrl + Space 또는 한영 또는 오른쪽 Alt 키. " + entry.note);
    // No more chords than any other row shows.
    const many = plain(binds.hangulEntry({state: "ready", keys: ["A", "B", "C", "D", "E", "F"]}));
    assert.equal(many.keys.length, binds.maxChords);
});

test("keys the input method did not list are not guessed", () => {
    for (const keys of [null, []]) {
        const entry = plain(binds.hangulEntry(hangulSeen("ready", keys)));
        assert.deepEqual(entry.keys, []);
        assert.match(entry.note, /Fcitx5 설정에서 볼 수 있어요/);
        assert.doesNotMatch(entry.note, /Ctrl|Space|한\/영/, "no key is named");
        assert.equal(catalog.accessibleName(entry), "한영 전환, " + entry.note);
    }
    // A name that is not a key chord is left out, not shown broken.
    const odd = plain(binds.hangulEntry({state: "ready", keys: ["Ctrl+", "", 7, "x".repeat(200), "한/영"]}));
    assert.deepEqual(odd.keys, [["한/영"]]);
});

test("the row is there only while Korean can be typed", () => {
    for (const state of ["framework-missing", "engine-missing", "other-framework"]) {
        const seen = hangulSeen(state, ["Control+space"]);
        if (seen) assert.equal(binds.hangulEntry(seen), null, state);
    }
    for (const value of [null, undefined, "ready", [], {}, {state: "ready "}, {keys: ["Ctrl+Space"]}])
        assert.equal(binds.hangulEntry(value), null);
});

test("글자 입력 sits after 창 관리 and is not confused with the layout switch", () => {
    const visible = catalog.visibleGroups({standalone: true, profileShortcuts: true});
    const live = binds.parse(reply(profileBinds()));
    const merged = binds.merge(catalog.groups, visible, live, catalog.spokenChord);
    const seen = hangulSeen("ready", ["Control+space", "Hangul"]);
    const groups = plain(binds.withInput(merged, seen));
    const ids = groups.map(group => group.id);
    assert.equal(ids.indexOf("input"), ids.indexOf("window") + 1);
    assert.equal(groups.length, merged.length + 1);
    const input = groups[ids.indexOf("input")];
    assert.equal(input.title, "글자 입력");
    assert.deepEqual(input.entries.map(entry => entry.id), ["hangul-toggle"]);
    // The layout switch keeps its own row, key and name.
    const layout = groups[ids.indexOf("window")].entries.find(entry => entry.id === "switch-keyboard-layout");
    assert.equal(layout.label, "자판 배열 바꾸기");
    assert.deepEqual(layout.keys, [["Super", "Space"]]);
    assert.ok(!ids.slice(0, ids.indexOf("input")).includes("input") && ids.filter(id => id === "input").length === 1);
    assert.ok(!catalog.groups.map(group => group.id).includes(binds.inputGroup.id), "no catalog group has this id");

    // Without the live keys there is no 창 관리 group: after 어디서나 then.
    const plainGroups = plain(binds.withInput(visible, seen));
    assert.deepEqual(plainGroups.map(group => group.id).slice(0, 2), ["global", "input"]);
    // Nothing to list leaves the very same list.
    assert.equal(binds.withInput(merged, null), merged);
    assert.equal(binds.withInput(merged, hangulSeen("framework-missing", null)), merged);
    assert.equal(binds.withInput(null, seen), null);
    // The list that came in is not changed.
    assert.equal(merged.length, groups.length - 1);
});

test("the row is found by its name and by its keys, and cannot be edited", () => {
    const visible = catalog.visibleGroups({standalone: true, profileShortcuts: true});
    const groups = binds.withInput(visible, hangulSeen("ready", ["Control+space", "Hangul"]));
    const found = text => plain(catalog.filterGroups(groups, text))
        .filter(group => group.id === "input").map(group => group.entries.map(entry => entry.id)).flat();
    for (const text of ["한영", "한영 전환", "글자 입력", "Ctrl+Space", "한/영"])
        assert.deepEqual(found(text), ["hangul-toggle"], text);
    assert.deepEqual(found("Super+Space"), []);
    // Without known keys it is still found by name.
    const unnamed = binds.withInput(visible, hangulSeen("ready", null));
    assert.equal(plain(catalog.filterGroups(unnamed, "한영")).filter(group => group.id === "input").length, 1);

    const edit = load("ShortcutEditLogic.js");
    const live = binds.parse(reply(profileBinds()));
    const entry = binds.hangulEntry(hangulSeen("ready", ["Control+space"]));
    assert.deepEqual(plain(edit.movable("input", entry, live, {commands: [], managed: []})), []);
});

test("the guide asks the daemon only in the standalone session and only reads", () => {
    const guideQml = fs.readFileSync(path.join(root, "companion-shell/ShortcutGuide.qml"), "utf8");
    assert.match(guideQml, /property string daemon: Quickshell\.env\("MARSHMALLOW_DAEMON"\) \|\| ""/);
    assert.match(guideQml, /readonly property bool inputSupported: daemon\.length > 0 && stateModel\.standaloneMode !== false/);
    assert.match(guideQml, /Binds\.withInput\(keyGroups, inputSupported \? inputSeen : null\)/);
    // The one request it ever makes is `status`.
    const asks = guideQml.match(/Hangul\.command\([^)]*\)/g);
    assert.deepEqual(asks, ['Hangul.command(daemon, "status", null)']);
    assert.match(guideQml, /if \(!visible \|\| !inputSupported \|\| inputReader\.running\) return;/);
    const start = fs.readFileSync(path.join(root, "companion-shell/start.sh"), "utf8");
    assert.match(start, /HangulInputLogic\.js/);
});

test("the guide ships the reader and shows what it read", () => {
    const start = fs.readFileSync(path.join(root, "companion-shell/start.sh"), "utf8");
    assert.match(start, /ShortcutBinds\.js ShortcutLiveKeys\.qml/);
    const guideQml = fs.readFileSync(path.join(root, "companion-shell/ShortcutGuide.qml"), "utf8");
    assert.match(guideQml, /Binds\.merge\(Catalog\.groups, catalogGroups, liveKeys, Catalog\.spokenChord\) : catalogGroups/);
    assert.match(guideQml, /wanted: guide\.visible/);
    const reader = fs.readFileSync(path.join(root, "companion-shell/ShortcutLiveKeys.qml"), "utf8");
    assert.match(reader, /readonly property bool supported: backend === "marshmallow"/);
    // Read only: the client is given no input and its output is never logged.
    assert.doesNotMatch(reader, /stdinEnabled|\.write\(|console\./);
});
