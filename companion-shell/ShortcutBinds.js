// SPDX-License-Identifier: MIT
.pragma library

// The keys the Marshmallow compositor matches right now, for the shortcut
// guide. `marshmallow-compositor msg binds` answers one JSON line:
//
//   {"ok":true,"binds":[{"keys":"Super+Q","action":"close","default":true},
//     {"keys":"Super+A","action":"spawn","shell":"toggleApps","default":false}],
//    "super_tap":{"action":"spawn","shell":"toggleApps"}}
//
// `shell` is there only for a binding that calls one of this shell's own
// functions; no other part of a command is ever sent, and none is kept here.
//
// Pure: no QML and no processes; ShortcutLiveKeys.qml runs the client and
// ShortcutGuide.qml shows the result. With a reading, the guide lists the
// keys that really work, says so when an action has no key, and warns when a
// global key takes a key that a panel uses.

// The compositor's own limit for one reply; a longer line is not its output.
var maxLineLength = 262144;
var maxRows = 2048;
var maxKeysLength = 96;
var maxNameLength = 64;
// Alternatives shown for one action.
var maxChords = 4;
// In the order the compositor writes them.
var modifierNames = ["Super", "Ctrl", "Alt", "Shift"];

// Key caps as ShortcutCatalog.js writes them, for xkb key names.
var capNames = {
    Return: "Enter", KP_Enter: "Enter", Escape: "Esc", Print: "PrtSc", space: "Space", Tab: "Tab",
    Left: "←", Right: "→", Up: "↑", Down: "↓",
    Prior: "PgUp", Next: "PgDn", Page_Up: "PgUp", Page_Down: "PgDn",
    BackSpace: "Backspace", grave: "`", minus: "-", equal: "=", plus: "+",
    bracketleft: "[", bracketright: "]", semicolon: ";", apostrophe: "'",
    comma: ",", period: ".", slash: "/", backslash: "\\"
};

// The shell function each global entry of the catalog is bound to, as
// standalone/session_profile.py writes the bindings.
var shellCalls = {
    "apps": "toggleApps", "windows": "toggleWindows",
    "switch-next": "switcher next", "switch-back": "switcher previous",
    "controls": "toggleControls", "notifications": "toggleNotifications",
    "island": "toggleIsland", "dock": "toggleDock",
    "capture-region": "capture region", "capture-full": "capture full",
    "lock": "lockScreen", "files": "openFileManager", "clipboard": "openClipboard"
};

// The compositor's own actions worth a row, in the order they are listed.
// An action without a key is left out: unlike the shell's functions, nothing
// else in the guide promises it.
var windowActions = [
    {action: "close", label: "창 닫기"},
    {action: "toggle-maximize", label: "창 최대화 또는 되돌리기"},
    {action: "toggle-fullscreen", label: "전체 화면 켜기 또는 끄기"},
    {action: "minimize", label: "창 최소화"},
    {action: "restore-minimized", label: "최소화한 창 되돌리기"},
    {action: "snap-left", label: "창을 왼쪽 절반에 붙이기"},
    {action: "snap-right", label: "창을 오른쪽 절반에 붙이기"},
    {action: "toggle-floating", label: "창 띄우기 또는 다시 붙이기"},
    {action: "toggle-overview", label: "모든 창 한눈에 보기"},
    {action: "workspace-previous", label: "이전 작업 공간으로 이동"},
    {action: "workspace-next", label: "다음 작업 공간으로 이동"},
    {action: "switch-keyboard-layout", label: "자판 배열 바꾸기"},
    {action: "zoom-in", label: "화면 확대"},
    {action: "zoom-out", label: "화면 축소"},
    {action: "zoom-reset", label: "화면 확대 끄기"},
    {action: "toggle-screen-reader", label: "화면 낭독기 켜기 또는 끄기"},
    {action: "reload-config", label: "컴포지터 설정 다시 읽기"},
    {action: "confirm-quit", label: "세션 종료 확인"},
    {action: "quit", label: "세션 즉시 종료 (비상용)"}
];
var windowGroup = {id: "window", title: "창 관리"};

function own(object, key) {
    return Object.prototype.hasOwnProperty.call(object, key);
}
function plainObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}

// argv for the compositor's own `msg` client; null when it must not be run.
function command(program) {
    if (typeof program !== "string" || !program || program.indexOf("\0") >= 0) return null;
    return [program, "msg", "binds"];
}

function capFor(key) {
    if (own(capNames, key)) return capNames[key];
    if (key.indexOf("XF86") === 0 && key.length > 4) return key.slice(4);
    return key.length === 1 ? key.toUpperCase() : key;
}

// "Super+Shift+S" as key caps, ["Super", "Shift", "S"]; null when it is not
// the compositor's spelling. A key's name never holds a "+": the plus key is
// called "plus".
function caps(keys) {
    if (typeof keys !== "string" || keys.length === 0 || keys.length > maxKeysLength) return null;
    var parts = keys.split("+");
    var key = parts.pop();
    if (!key || /[\u0000-\u001f\u007f]/.test(key)) return null;
    var result = [];
    for (var i = 0; i < parts.length; i++) {
        if (modifierNames.indexOf(parts[i]) < 0 || result.indexOf(parts[i]) >= 0) return null;
        result.push(parts[i]);
    }
    result.sort(function (a, b) { return modifierNames.indexOf(a) - modifierNames.indexOf(b); });
    result.push(capFor(key));
    return result;
}

// One spelling per chord, whatever order or case its caps were written in.
function chordId(chord) {
    if (!Array.isArray(chord) || chord.length === 0) return "";
    var held = [];
    for (var i = 0; i < chord.length - 1; i++) {
        var index = modifierNames.indexOf(chord[i]);
        if (index < 0) return "";
        if (held.indexOf(index) < 0) held.push(index);
    }
    held.sort();
    var names = held.map(function (index) { return modifierNames[index].toLowerCase(); });
    names.push(String(chord[chord.length - 1]).toLowerCase());
    return names.join("+");
}

function chordText(chord) {
    return chord.join(" + ");
}

function word(value) {
    return typeof value === "string" && value.length > 0 && value.length <= maxNameLength
        && /^[A-Za-z][A-Za-z0-9_ -]*$/.test(value) ? value : "";
}

// The client prints the compositor's one reply line; anything after it is not
// part of the answer.
function replyLine(text) {
    if (typeof text !== "string") return "";
    var lines = text.split("\n");
    for (var i = 0; i < lines.length; i++) {
        var line = lines[i].replace(/\r$/, "");
        if (line.length > 0) return line;
    }
    return "";
}

// The reply as rows, or null when it is not a usable reply. A row the guide
// cannot show (a key it cannot read) is counted in `skipped`, never guessed.
//   rows:     [{caps, id, keys, action, shell, builtIn}], in the compositor's order;
//             `keys` is the compositor's own spelling, for asking it to move the key
//   superTap: null, or {shell} for what a tap on Super alone runs
function parse(text) {
    if (typeof text !== "string" || text.length === 0 || text.length > maxLineLength) return null;
    var value;
    try { value = JSON.parse(text); } catch (_) { return null; }
    if (!plainObject(value) || value.ok !== true || !Array.isArray(value.binds)) return null;
    if (value.binds.length > maxRows) return null;
    var rows = [];
    var seen = {};
    var skipped = 0;
    for (var i = 0; i < value.binds.length; i++) {
        var bind = value.binds[i];
        var chord = plainObject(bind) ? caps(bind.keys) : null;
        var action = plainObject(bind) ? word(bind.action) : "";
        var id = chord ? chordId(chord) : "";
        // The compositor lists every key once; a second row for one is not its output.
        if (!chord || !action || !id || own(seen, id)) {
            skipped += 1;
            continue;
        }
        seen[id] = true;
        rows.push({caps: chord, id: id, keys: bind.keys, action: action,
                   shell: action === "spawn" ? word(bind.shell) : "", builtIn: bind["default"] === true});
    }
    var tap = plainObject(value.super_tap) ? {shell: word(value.super_tap.shell)} : null;
    return {rows: rows, superTap: tap, skipped: skipped};
}

// Every chord that calls the shell function `call`, Super alone first.
function keysForCall(live, call) {
    var keys = [];
    if (!live || !call) return keys;
    if (live.superTap && live.superTap.shell === call) keys.push(["Super"]);
    for (var i = 0; i < live.rows.length && keys.length < maxChords; i++)
        if (live.rows[i].shell === call) keys.push(live.rows[i].caps);
    return keys;
}

// Every chord bound to the compositor action `action`.
function keysForAction(live, action) {
    var keys = [];
    if (!live || !action || action === "spawn") return keys;
    for (var i = 0; i < live.rows.length && keys.length < maxChords; i++)
        if (live.rows[i].action === action) keys.push(live.rows[i].caps);
    return keys;
}

// The live row bound to this chord, or null.
function holder(live, chord) {
    var id = chordId(chord);
    if (!live || !id) return null;
    for (var i = 0; i < live.rows.length; i++)
        if (live.rows[i].id === id) return live.rows[i];
    return null;
}

function globalEntries(all) {
    for (var i = 0; i < all.length; i++)
        if (all[i].id === "global") return all[i].entries;
    return [];
}

// What a live row does, in the guide's words. A command that is not one of
// the shell's functions is only ever "another program".
function rowLabel(all, row) {
    if (row.shell) {
        var entries = globalEntries(all);
        for (var i = 0; i < entries.length; i++)
            if (shellCalls[entries[i].id] === row.shell) return entries[i].label;
        return "셸 기능";
    }
    if (row.action === "spawn") return "다른 프로그램 실행";
    for (var j = 0; j < windowActions.length; j++)
        if (windowActions[j].action === row.action) return windowActions[j].label;
    return row.action;
}

// An action of the guide that has no key now. If one of the keys it is
// documented with does something else, that is said too. `say` writes a
// chord: as key caps for the eye, spelled out for a screen reader.
function unboundNote(all, live, entry, say) {
    for (var i = 0; i < entry.keys.length; i++) {
        var taken = holder(live, entry.keys[i]);
        if (taken) return "지정된 키가 없어요. " + say(entry.keys[i]) + " 키는 지금 ‘" + rowLabel(all, taken) + "’에 쓰여요.";
    }
    return "지정된 키가 없어요.";
}

// A panel's own key that a global key takes first, or "".
function shadowNote(all, live, entry, say) {
    for (var i = 0; i < entry.keys.length; i++) {
        var taken = holder(live, entry.keys[i]);
        if (taken) return say(entry.keys[i]) + " 키는 전역 단축키 ‘" + rowLabel(all, taken) + "’에 먼저 쓰여서 여기서는 동작하지 않을 수 있어요.";
    }
    return "";
}

function find(list, id) {
    for (var i = 0; i < list.length; i++)
        if (list[i].id === id) return list[i];
    return null;
}

// The guide's groups with the keys that really work.
//   all:     ShortcutCatalog.groups (every entry, for labels and default keys)
//   visible: ShortcutCatalog.visibleGroups(context), what the session lists
//   live:    parse(reply)
// - A global entry shows the keys bound to its shell function. Without one it
//   stays listed with `unbound` and a `note`; an entry the catalog hides for
//   this profile appears only once it really has a key.
// - A "창 관리" group lists the compositor's own actions that have a key.
// - Any other entry whose key a global binding takes first gets a `note`.
// Entries keep the catalog's shape ({id, keys, label, needs}); a note comes
// with `spokenNote`, the same sentence with its keys written by `speak`
// (ShortcutCatalog.spokenChord) for a screen reader.
function merge(all, visible, live, speak) {
    if (!live || !Array.isArray(all) || !Array.isArray(visible)) return visible;
    var spoken = typeof speak === "function" ? speak : chordText;
    var result = [];
    for (var g = 0; g < all.length; g++) {
        var group = all[g];
        var shown = find(visible, group.id);
        var entries = [];
        if (group.id === "global") {
            for (var e = 0; e < group.entries.length; e++) {
                var entry = group.entries[e];
                var listed = shown ? find(shown.entries, entry.id) : null;
                var call = own(shellCalls, entry.id) ? shellCalls[entry.id] : "";
                if (!call) {
                    if (listed) entries.push(listed);
                    continue;
                }
                var keys = keysForCall(live, call);
                if (keys.length > 0) entries.push({id: entry.id, keys: keys, label: entry.label, needs: entry.needs});
                else if (listed) entries.push({id: entry.id, keys: [], label: entry.label, needs: entry.needs,
                                               unbound: true, note: unboundNote(all, live, entry, chordText),
                                               spokenNote: unboundNote(all, live, entry, spoken)});
            }
        } else if (shown) {
            for (var s = 0; s < shown.entries.length; s++) {
                var panel = shown.entries[s];
                var note = shadowNote(all, live, panel, chordText);
                entries.push(note ? {id: panel.id, keys: panel.keys, label: panel.label, needs: panel.needs,
                                     shadowed: true, note: note,
                                     spokenNote: shadowNote(all, live, panel, spoken)} : panel);
            }
        }
        if (entries.length > 0) result.push({id: group.id, title: group.title, entries: entries});
        if (group.id === "global") {
            var windows = [];
            for (var w = 0; w < windowActions.length; w++) {
                var bound = keysForAction(live, windowActions[w].action);
                if (bound.length > 0) windows.push({id: windowActions[w].action, keys: bound,
                                                    label: windowActions[w].label, needs: "standalone"});
            }
            if (windows.length > 0) result.push({id: windowGroup.id, title: windowGroup.title, entries: windows});
        }
    }
    return result;
}

// --- 한영 전환 ---------------------------------------------------------------
// Switching between Korean and English is not a key of the compositor or of
// the shell: the input method (fcitx5) takes it. It gets a row of its own,
// in a group of its own, so that it is not mistaken for "자판 배열 바꾸기"
// (switch-keyboard-layout), which changes the xkb layout.
var inputGroup = {id: "input", title: "글자 입력"};
var hangulLabel = "한영 전환";
var hangulNote = "입력기(Fcitx5)가 받는 키예요. ‘자판 배열 바꾸기’와는 다른 동작이에요.";
// fcitx5's settings file does not list the keys: its built-in ones are not guessed.
var hangulNoKeysNote = "입력기(Fcitx5)가 받는 키예요. 어떤 키인지는 Fcitx5 설정에서 볼 수 있어요.";

// The row for HangulInputLogic.status() of the daemon's report, or null.
// Only while Korean can really be typed (state "ready"). `seen.keys` are the
// names printed on keys ("Ctrl+Space", "한/영"); each becomes one chord.
function hangulEntry(seen) {
    if (!plainObject(seen) || seen.state !== "ready") return null;
    var keys = [];
    var named = Array.isArray(seen.keys) ? seen.keys : [];
    for (var i = 0; i < named.length && keys.length < maxChords; i++) {
        var name = named[i];
        if (typeof name !== "string" || name === "" || name.length > maxKeysLength) continue;
        var chord = name.split("+");
        if (chord.indexOf("") >= 0) continue;
        keys.push(chord);
    }
    var note = keys.length > 0 ? hangulNote : hangulNoKeysNote;
    return {id: "hangul-toggle", keys: keys, label: hangulLabel, needs: "standalone", note: note, spokenNote: note};
}

// `groups` with the 글자 입력 group after 창 관리, or after 어디서나 where
// there is none, when there is a row to list. Otherwise `groups` itself.
function withInput(groups, seen) {
    var entry = hangulEntry(seen);
    if (!entry || !Array.isArray(groups)) return groups;
    var at = -1;
    for (var g = 0; g < groups.length; g++)
        if (plainObject(groups[g]) && (groups[g].id === windowGroup.id || (groups[g].id === "global" && at < 0))) at = g;
    var result = groups.slice();
    var group = {id: inputGroup.id, title: inputGroup.title, entries: [entry]};
    if (at < 0) result.push(group);
    else result.splice(at + 1, 0, group);
    return result;
}

// How many listed actions have no key or lose their key to a global one.
function issueCount(groups) {
    var count = 0;
    if (!Array.isArray(groups)) return 0;
    for (var g = 0; g < groups.length; g++)
        for (var e = 0; e < groups[g].entries.length; e++)
            if (groups[g].entries[e].unbound === true || groups[g].entries[e].shadowed === true) count += 1;
    return count;
}
