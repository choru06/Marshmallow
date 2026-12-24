// SPDX-License-Identifier: MIT
.pragma library
.import "ShortcutBinds.js" as Binds

// What the shortcut editor knows and says. A key is moved by
// standalone/shortcut_settings.py, which owns one marked block at the end of
// the user's compositor.toml; this file builds its command lines, reads its
// one JSON line and decides, from the live keys of ShortcutBinds.js, which
// rows of the guide can be edited at all.
//
// Pure: no QML and no processes. ShortcutEditSheet.qml is the form and
// ShortcutGuide.qml runs the helper.

// Read from QML and the tests, so these are `var`.
// The modifier chips, in the order the compositor writes them (MODIFIERS in
// shortcut_settings.py).
var modifierNames = ["Super", "Ctrl", "Alt", "Shift"];
// Keys of one `reset`, and arguments of one command (MAX_ARGUMENTS there).
var maxResetKeys = 16;

// The one line that says why a combination cannot simply be pressed here.
var pressHint = "이미 쓰이는 조합은 누르는 순간 동작해서 이 화면에 닿지 않아요. 함께 누를 키는 아래에서 고르고, 나머지 키 하나만 눌러 주세요.";

// Qt::Key values. This file is also loaded without QML, so they are numbers.
const keyEscape = 0x01000000;
const namedKeys = {
    0x01000001: "Tab", 0x01000002: "Tab",   // Backtab is Tab with Shift held
    0x01000003: "BackSpace", 0x01000004: "Return", 0x01000006: "Insert", 0x01000007: "Delete",
    0x01000009: "Print", 0x01000010: "Home", 0x01000011: "End",
    0x01000012: "Left", 0x01000013: "Up", 0x01000014: "Right", 0x01000015: "Down",
    0x01000016: "Prior", 0x01000017: "Next", 0x20: "space",
    // The keys of a keyboard's punctuation, by the sign they carry unshifted.
    0x60: "grave", 0x2d: "minus", 0x3d: "equal", 0x5b: "bracketleft", 0x5d: "bracketright", 0x5c: "backslash",
    0x3b: "semicolon", 0x27: "apostrophe", 0x2c: "comma", 0x2e: "period", 0x2f: "slash"
};
// Shift, Control, Meta, Alt, CapsLock, NumLock, ScrollLock, Super and Hyper
// (left and right), AltGr: pressed alone they are not a key to bind.
const modifierKeys = [0x01000020, 0x01000021, 0x01000022, 0x01000023, 0x01000024, 0x01000025, 0x01000026,
                      0x01000053, 0x01000054, 0x01000056, 0x01000057, 0x01001103];
const firstFunctionKey = 0x01000030;
const functionKeys = 24;

// Keys that, alone or with Shift only, type or move; they are given to a
// shortcut only with Super, Ctrl or Alt (usable_alone in shortcut_settings.py).
const aloneKeys = /^(f[0-9]{1,2}|xf86[a-z0-9_]+|print|pause|scroll_lock|sys_req|help)$/;
const keyPattern = /^[A-Za-z0-9_]{1,64}$/;
const revisionPattern = /^(missing|[0-9a-f]{64})$/;
const errorPattern = /^[a-z-]{1,40}$/;
const actionPattern = /^[A-Za-z0-9_ -]{1,96}$/;
const identityPattern = /^[A-Za-z0-9_+]{1,96}$/;

function plainObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}

// "escape", "modifier", or the compositor's name of the key that Qt reports
// as `key`; "" for a key that cannot be given to a shortcut here.
function keyName(key, keypad) {
    if (typeof key !== "number") return "";
    if (key === keyEscape) return "escape";
    if (modifierKeys.indexOf(key) >= 0) return "modifier";
    if (keypad === true) return key === 0x01000005 ? "KP_Enter" : "";
    if (key >= 0x41 && key <= 0x5a) return String.fromCharCode(key);
    if (key >= 0x30 && key <= 0x39) return String.fromCharCode(key);
    if (key >= firstFunctionKey && key < firstFunctionKey + functionKeys) return "F" + (key - firstFunctionKey + 1);
    return Object.prototype.hasOwnProperty.call(namedKeys, key) ? namedKeys[key] : "";
}

// {held: ["Super", "Shift"], key: "W"} of the compositor's spelling, or null.
// Only the four modifier names and one plain key name are taken.
function parts(keys) {
    if (typeof keys !== "string" || keys.length === 0 || keys.length > Binds.maxKeysLength) return null;
    const names = keys.split("+");
    const key = names.pop();
    if (!keyPattern.test(key)) return null;
    for (let i = 0; i < names.length; i++)
        if (modifierNames.indexOf(names[i]) < 0 || names.indexOf(names[i]) !== i) return null;
    return {held: modifierNames.filter(name => names.indexOf(name) >= 0), key: key};
}

// The combination of the chips and the pressed key, as the helper takes it.
function combination(held, key) {
    if (typeof key !== "string" || !keyPattern.test(key) || !plainObject(held) && !Array.isArray(held)) return "";
    const names = modifierNames.filter(name => Array.isArray(held) ? held.indexOf(name) >= 0 : held[name] === true);
    return names.concat([key.length === 1 ? key.toUpperCase() : key]).join("+");
}

function usableAlone(keys) {
    const split = parts(keys);
    if (!split) return false;
    return split.held.some(name => name !== "Shift") || aloneKeys.test(split.key.toLowerCase());
}

function chordId(keys) {
    const chord = Binds.caps(keys);
    return chord ? Binds.chordId(chord) : "";
}
// "Super + W", for the eye.
function chordText(keys) {
    const chord = Binds.caps(keys);
    return chord ? chord.join(" + ") : "";
}

// A key as the helper compares keys ("Super+Shift+s"): the name it lists a
// key under whose command it can copy (identity in shortcut_settings.py).
function identity(keys) {
    const split = parts(keys);
    return split ? split.held.concat([split.key.toLowerCase()]).join("+") : "";
}

function validRevision(text) {
    return typeof text === "string" && revisionPattern.test(text);
}

// One entry of the helper's block, {keys, id, action}, or null.
function managedEntry(value) {
    if (!plainObject(value) || !parts(value.keys) || typeof value.action !== "string"
            || !actionPattern.test(value.action)) return null;
    const id = chordId(value.keys);
    return id ? {keys: value.keys, id: id, action: value.action} : null;
}
function managedList(list) {
    if (!Array.isArray(list) || list.length > Binds.maxRows) return null;
    const result = [];
    for (let i = 0; i < list.length; i++) {
        const entry = managedEntry(list[i]);
        if (!entry) return null;
        result.push(entry);
    }
    return result;
}

// The `get` reply as the guide keeps it, or null:
//   {editable, reason, revision, managed: [{keys, id, action}], commands, accepted}
// `commands` names the keys whose command is written in the file; only those
// keys of a shell action can be moved, because a command is copied, never
// guessed.
function commandKeys(list) {
    if (!Array.isArray(list) || list.length > Binds.maxRows
            || list.some(item => typeof item !== "string" || !identityPattern.test(item))) return null;
    return list.slice();
}
function state(value) {
    if (!plainObject(value) || value.ok !== true || typeof value.editable !== "boolean"
            || typeof value.reason !== "string" || value.reason.length > 64) return null;
    const managed = managedList(value.managed);
    const commands = commandKeys(value.spawn_keys);
    if (!managed || !commands) return null;
    if (value.revision !== "" && !validRevision(value.revision)) return null;
    if (value.editable && value.revision === "") return null;
    return {editable: value.editable, reason: value.reason, revision: value.revision, managed: managed,
            commands: commands,
            // false: the compositor refuses the file as it is, so it would refuse any edit of it.
            accepted: value.accepted === true ? true : value.accepted === false ? false : null};
}

function editable(seen) {
    return !!seen && seen.editable === true && seen.accepted !== false && validRevision(seen.revision);
}

// The live rows a row of the guide stands for: the keys that can be moved.
// Only the two groups that list the compositor's own bindings have any. A
// key that calls the shell is moved with its command, so its command has to
// be in the file (`seen.commands`); a built-in command is not.
function movable(groupId, entry, live, seen) {
    const result = [];
    if (!live || !Array.isArray(live.rows) || !plainObject(entry) || typeof entry.id !== "string"
            || !seen || !Array.isArray(seen.commands)) return result;
    const call = groupId === "global" && Object.prototype.hasOwnProperty.call(Binds.shellCalls, entry.id)
        ? Binds.shellCalls[entry.id] : "";
    if (groupId !== "window" && !call) return result;
    for (let i = 0; i < live.rows.length && result.length < Binds.maxChords; i++) {
        const row = live.rows[i];
        const mine = call ? row.shell === call : row.action === entry.id && row.action !== "spawn";
        // A key spelled in a way the helper would not take is left alone.
        if (!mine || !parts(row.keys) || (call && seen.commands.indexOf(identity(row.keys)) < 0)) continue;
        result.push({keys: row.keys, caps: row.caps, id: row.id, action: row.action, shell: row.shell});
    }
    return result;
}

function globalEntry(all, id) {
    if (!Array.isArray(all)) return null;
    for (let g = 0; g < all.length; g++) {
        if (all[g].id !== "global") continue;
        for (let e = 0; e < all[g].entries.length; e++)
            if (all[g].entries[e].id === id) return all[g].entries[e];
    }
    return null;
}

// The keys to hand to `reset` so that this row is as the file and the
// compositor have it without the editor:
// - a key the editor gave it, and
// - for a shell action, a key it is documented with that the editor now
//   binds to something else or to nothing.
function resetKeys(groupId, entry, all, live, seen) {
    const result = [];
    if (!editable(seen) || seen.managed.length === 0) return result;
    const mine = movable(groupId, entry, live, seen).map(chord => chord.id);
    const wanted = [];
    for (let i = 0; i < seen.managed.length; i++) {
        const item = seen.managed[i];
        if (item.action !== "none" && mine.indexOf(item.id) >= 0) wanted.push(item);
    }
    const documented = groupId === "global" && Object.prototype.hasOwnProperty.call(Binds.shellCalls, entry.id)
        ? globalEntry(all, entry.id) : null;
    if (documented) {
        const ids = documented.keys.map(chord => Binds.chordId(chord)).filter(id => id && mine.indexOf(id) < 0);
        for (let j = 0; j < seen.managed.length; j++)
            if (ids.indexOf(seen.managed[j].id) >= 0 && wanted.indexOf(seen.managed[j]) < 0) wanted.push(seen.managed[j]);
    }
    for (let k = 0; k < wanted.length && result.length < maxResetKeys; k++) result.push(wanted[k].keys);
    return result;
}

// What a row of the guide offers: {chords, reset, editable}.
function rowState(groupId, entry, all, live, seen) {
    const none = {chords: [], reset: [], editable: false};
    if (!editable(seen) || !live || !plainObject(entry)) return none;
    const chords = movable(groupId, entry, live, seen);
    const reset = resetKeys(groupId, entry, all, live, seen);
    return {chords: chords, reset: reset, editable: chords.length > 0 || reset.length > 0};
}

// What already runs on `target` when it is not the action being moved:
// {label, keys}, or null. `source` is one of movable()'s chords.
function conflict(all, live, source, target) {
    const chord = Binds.caps(target);
    const row = chord ? Binds.holder(live, chord) : null;
    if (!row || !source || row.id === source.id) return null;
    // A second key of the same action is not taken from anything.
    if (row.action === source.action && row.shell === source.shell && (row.action !== "spawn" || row.shell)) return null;
    return {label: Binds.rowLabel(all, row), keys: row.keys};
}

// Why "적용" cannot be pressed yet, or "".
function problem(source, target) {
    if (!source) return "";
    if (!target) return "키를 하나 눌러 주세요.";
    if (chordId(target) === source.id) return "지금 쓰는 키와 같아요.";
    if (!usableAlone(target)) return "글자, 숫자, Tab, Enter, 방향키 같은 키는 Super, Ctrl, Alt 중 하나와 함께 써야 해요.";
    return "";
}

function conflictText(label) {
    return "이미 ‘" + label + "’에 쓰이고 있어요. 바꾸면 그 동작은 키가 없어져요.";
}

// What the key field says about a press it did not take.
function pressText(name) {
    if (name === "") return "여기서 쓸 수 없는 키예요. 한글 상태라면 영문으로 바꾸고, Shift 없이 그 키만 눌러 주세요.";
    return "";
}

// argv for one run of the helper, or null.
//   get
//   move {from, to, takeOver}
//   reset {keys: [...]}
//   reset-all
function command(script, verb, request, revision) {
    if (typeof script !== "string" || script === "" || script.indexOf("\0") >= 0) return null;
    const base = ["python3", "-B", script];
    if (verb === "get") return base.concat(["get"]);
    if (!validRevision(revision)) return null;
    const tail = ["--expected", revision];
    if (verb === "reset-all") return base.concat(["reset-all"], tail);
    if (!plainObject(request)) return null;
    if (verb === "move") {
        if (!parts(request.from) || !parts(request.to) || chordId(request.from) === chordId(request.to)) return null;
        return base.concat(["move", "--from", request.from, "--to", request.to],
                           request.takeOver === true ? ["--take-over"] : [], tail);
    }
    if (verb === "reset") {
        const keys = request.keys;
        if (!Array.isArray(keys) || keys.length === 0 || keys.length > maxResetKeys
                || keys.some(item => !parts(item))) return null;
        return base.concat(["reset", "--keys"], keys, tail);
    }
    return null;
}

// The helper's line after a change, or null:
//   {ok: true, changed, revision, managed, commands, displaced: null | {keys, action}}
//   {ok: false, error, holder: null | {keys, action}}
function result(value) {
    if (!plainObject(value) || typeof value.ok !== "boolean") return null;
    const named = item => plainObject(item) && parts(item.keys) && typeof item.action === "string"
        && (item.action === "" || actionPattern.test(item.action)) ? {keys: item.keys, action: item.action} : null;
    if (!value.ok) {
        if (typeof value.error !== "string" || !errorPattern.test(value.error)) return null;
        return {ok: false, error: value.error, holder: value.error === "key-in-use" ? named(value.holder) : null};
    }
    const managed = managedList(value.managed);
    const commands = commandKeys(value.spawn_keys);
    if (value.event !== "applied" || !managed || !commands || !validRevision(value.revision)
            || typeof value.changed !== "boolean") return null;
    return {ok: true, changed: value.changed, revision: value.revision, managed: managed, commands: commands,
            displaced: named(value.displaced)};
}

// What is known after a change the helper reported.
function merged(seen, outcome) {
    if (!seen || !outcome || outcome.ok !== true) return seen;
    return {editable: seen.editable, reason: seen.reason, revision: outcome.revision, managed: outcome.managed,
            commands: outcome.commands, accepted: seen.accepted};
}

// Why no key can be changed here. Texts are kept here, never taken from a reply.
function reasonText(seen) {
    if (!seen) return "";
    if (seen.editable) {
        return seen.accepted === false
            ? "지금 설정 파일에 컴포지터가 받아들이지 않는 부분이 있어서 여기서는 키를 바꿀 수 없어요. 파일을 고친 뒤 다시 열어 주세요."
            : "";
    }
    switch (seen.reason) {
    case "safe-mode": return "안전 모드에서는 기본 단축키로 동작해서 여기서 키를 바꿀 수 없어요.";
    case "markers-damaged":
    case "block-damaged":
        return "설정 파일에서 단축키 편집 구역이 손으로 바뀌어서 여기서는 키를 바꿀 수 없어요. 파일에서 그 구역을 고치거나 지워 주세요.";
    case "block-not-last":
        return "설정 파일에서 단축키 편집 구역 아래에 다른 단축키가 있어서 여기서는 키를 바꿀 수 없어요. 직접 쓴 단축키를 그 구역 위로 옮겨 주세요.";
    case "config-invalid":
        return "설정 파일을 읽을 수 없어서 여기서는 키를 바꿀 수 없어요. 파일을 고친 뒤 다시 열어 주세요.";
    case "toml-unavailable":
        return "이 컴퓨터의 Python이 오래되어 여기서는 키를 바꿀 수 없어요.";
    case "symlink":
    case "unsupported-file":
    case "unsupported-layout":
        return "설정 파일을 안전하게 바꿀 수 없는 상태라서 여기서는 키를 바꿀 수 없어요. 파일에서 직접 바꿔 주세요.";
    default: return "";
    }
}

function failureText(code) {
    switch (code) {
    case "conflict": return "그 사이 설정 파일이 바뀌어서 그대로 두었어요. 다시 읽었으니 한 번 더 해 보세요.";
    case "busy": return "다른 변경이 아직 진행 중이에요. 잠시 뒤 다시 해 보세요.";
    case "key-in-use": return "그 키는 이미 다른 동작에 쓰이고 있어요.";
    case "not-bound": return "그 키는 지금 쓰이지 않아요. 목록을 다시 읽었어요.";
    case "not-editable": return "이 키가 실행하는 명령을 설정 파일에서 찾지 못해서 여기서는 바꿀 수 없어요.";
    case "same-key": return "지금 쓰는 키와 같아요.";
    case "unsafe-keys": return "글자, 숫자, Tab, Enter, 방향키 같은 키는 Super, Ctrl, Alt 중 하나와 함께 써야 해요.";
    case "too-many-bindings": return "설정 파일에 단축키가 너무 많아서 더 넣을 수 없어요.";
    case "too-large": return "설정 파일이 너무 커서 더 넣을 수 없어요.";
    case "config-rejected": return "컴포지터가 바뀐 설정을 받아들이지 않아서 바꾸지 않았어요.";
    case "reload-failed":
    case "reload-timeout": return "바꾼 설정을 적용하지 못해서 원래대로 두었어요.";
    case "restore-failed": return "원래 설정으로 되돌리지 못했어요. 설정 파일을 확인해 주세요.";
    case "compositor-unavailable":
    case "binds-unavailable": return "마시멜로 컴포지터에 물어보지 못해서 바꾸지 않았어요.";
    case "safe-mode": return "안전 모드에서는 바꿀 수 없어요.";
    case "markers-damaged":
    case "block-damaged":
    case "block-not-last":
    case "config-invalid":
    case "toml-unavailable":
    case "unsupported-layout":
    case "unsupported-file":
    case "symlink": return "설정 파일을 여기서 고칠 수 없어서 바꾸지 않았어요.";
    default: return "단축키를 바꾸지 못했어요. 목록을 다시 읽었어요.";
    }
}

// What a finished change did, for the line above the list.
//   kind: "move" (with `label` and the new key), "reset" or "reset-all"
//   lost: the action whose key was taken, in the guide's words, or ""
function successText(kind, label, target, changed, lost) {
    if (changed === false) return "바꿀 것이 없었어요.";
    if (kind === "reset-all") return "모든 단축키를 기본값으로 되돌렸어요.";
    if (kind === "reset") return "‘" + label + "’ 키를 기본값으로 되돌렸어요.";
    const moved = "‘" + label + "’ 키를 " + chordText(target) + "(으)로 바꿨어요.";
    return lost ? moved + " ‘" + lost + "’에는 이제 키가 없어요." : moved;
}
