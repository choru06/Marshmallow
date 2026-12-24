// SPDX-License-Identifier: MIT
.pragma library

// What the keyboard accessibility card knows and says: sticky keys, bounce
// keys, slow keys, mouse keys and the switch that makes Right Alt the Hangul
// (한/영) key. Everything comes from one JSON line of
// standalone/keyboard_access_settings.py; a line that is missing, malformed
// or at odds with itself is not used, and no value is guessed here.

// Read from QML and the tests, so these are `var`.
// The order the helper keeps too (KEYS in keyboard_access_settings.py).
var keys = ["sticky_keys", "bounce_keys_ms", "slow_keys_ms", "mouse_keys", "right_alt_hangul"];
// What "기본값으로" writes (DEFAULTS in keyboard_access_settings.py): all off.
var defaults = {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: false, right_alt_hangul: false};
// The longest interval the compositor accepts (MAX_BOUNCE_MS).
var maxBounceMs = 2000;
// The slider: off, then up to one second in steps of 50 ms.
var bounceStep = 50;
var bounceSliderMax = 1000;
// Slow keys: the same limit (MAX_SLOW_MS) and the same slider.
var maxSlowMs = 2000;
var slowStep = 50;
var slowSliderMax = 1000;

const sources = ["config", "default", "invalid", "unknown"];
const reloads = ["confirmed", "requested", "unchanged"];

function plainObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}

function validValue(key, value) {
    if (key === "sticky_keys" || key === "mouse_keys" || key === "right_alt_hangul") return typeof value === "boolean";
    if (key === "bounce_keys_ms") return Number.isInteger(value) && value >= 0 && value <= maxBounceMs;
    if (key === "slow_keys_ms") return Number.isInteger(value) && value >= 0 && value <= maxSlowMs;
    return false;
}

function validRevision(text) {
    return typeof text === "string" && /^(missing|[0-9a-f]{64})$/.test(text);
}

// {values, sources, revision} of a reply, or null. Every setting has to be
// there with a value of its own kind.
function snapshot(value) {
    if (!plainObject(value) || !plainObject(value.values) || !plainObject(value.sources)) return null;
    const values = {}, from = {};
    for (let i = 0; i < keys.length; ++i) {
        const key = keys[i];
        if (!validValue(key, value.values[key]) || sources.indexOf(value.sources[key]) < 0) return null;
        values[key] = value.values[key];
        from[key] = value.sources[key];
    }
    // An unreadable file has no revision; nothing can be changed from it.
    if (value.revision !== "" && !validRevision(value.revision)) return null;
    return {values: values, sources: from, revision: value.revision};
}

// The `get` reply as the card keeps it, or null.
function state(value) {
    if (!plainObject(value) || value.ok !== true || typeof value.writable !== "boolean"
            || typeof value.reason !== "string" || value.reason.length > 64) return null;
    const seen = snapshot(value);
    if (!seen || (value.writable && seen.revision === "")) return null;
    seen.writable = value.writable;
    seen.reason = value.reason;
    // false: the compositor refuses the file as it is, so it would refuse any edit of it.
    seen.accepted = value.accepted === true ? true : value.accepted === false ? false : null;
    return seen;
}

function editable(seen) {
    return !!seen && seen.writable === true && seen.accepted !== false && validRevision(seen.revision);
}

// What is known after a change that reported a snapshot.
function merged(seen, result) {
    if (!seen || !result || !result.snapshot) return seen;
    return {values: result.snapshot.values, sources: result.snapshot.sources, revision: result.snapshot.revision,
            writable: seen.writable, reason: seen.reason, accepted: seen.accepted};
}

// A slider amount as whole milliseconds up to `limit`, or NaN.
function interval(amount, limit) {
    if (typeof amount !== "number" || !Number.isFinite(amount)) return NaN;
    return Math.max(0, Math.min(limit, Math.round(amount)));
}

// A slider amount as whole milliseconds the compositor accepts, or NaN.
function bounceValue(amount) { return interval(amount, maxBounceMs); }
function slowValue(amount) { return interval(amount, maxSlowMs); }

// False for a setting the helper cannot read in a file it can otherwise
// change: its table is written in a way the helper does not edit.
function settable(seen, key) {
    return editable(seen) && keys.indexOf(key) >= 0 && seen.sources[key] !== "unknown";
}

// One setting as a request, or null when it is not a change worth asking for.
function change(seen, key, value) {
    if (!settable(seen, key)) return null;
    if (key === "bounce_keys_ms") value = bounceValue(value);
    if (key === "slow_keys_ms") value = slowValue(value);
    if (!validValue(key, value)) return null;
    // A key the file does not state already means its default.
    if (seen.values[key] === value && seen.sources[key] !== "invalid") return null;
    const request = {};
    request[key] = value;
    return request;
}

// True while "기본값으로" would change something.
function differs(seen) {
    if (!seen) return false;
    return keys.some(key => seen.values[key] !== defaults[key] || seen.sources[key] === "invalid");
}

// argv for one run of the helper, or null.
function command(script, verb, request, revision) {
    if (typeof script !== "string" || script === "" || script.indexOf("\0") >= 0) return null;
    const base = ["python3", "-B", script];
    if (verb === "get") return base.concat(["get"]);
    if (!validRevision(revision)) return null;
    const tail = ["--expected", revision];
    if (verb === "reset") return base.concat(["reset"], tail);
    if (verb !== "set" || !plainObject(request)) return null;
    const names = Object.keys(request);
    if (!names.length || names.some(key => !validValue(key, request[key]))) return null;
    return base.concat(["set", JSON.stringify(request)], tail);
}

// How a `set` or `reset` ended, from the helper's one reply:
// {kind: "applied", snapshot, reload} or {kind: "failed", error}. A reply that
// cannot be read is a failure without a reason.
function outcome(value) {
    if (!plainObject(value)) return {kind: "failed", error: ""};
    if (value.ok === true && value.event === "applied") {
        const seen = snapshot(value);
        if (seen && validRevision(seen.revision) && reloads.indexOf(value.reload) >= 0)
            return {kind: "applied", snapshot: seen, reload: value.reload};
        return {kind: "failed", error: ""};
    }
    const code = value.ok === false && typeof value.error === "string" && /^[a-z-]{1,40}$/.test(value.error)
        ? value.error : "";
    return {kind: "failed", error: code};
}

// Why nothing can be changed here. Texts are kept here, never taken from a reply.
function reasonText(seen) {
    if (!seen) return "";
    if (seen.writable) {
        return seen.accepted === false
            ? "지금 설정 파일에 컴포지터가 받아들이지 않는 부분이 있어서 여기서는 바꿀 수 없어요. 파일을 고친 뒤 다시 확인해 주세요."
            : "";
    }
    switch (seen.reason) {
    case "safe-mode": return "안전 모드에서는 기본 설정으로 동작해서 여기서 바꿀 수 없어요.";
    case "unsupported-layout":
        return "설정 파일의 접근성 부분이 여기서 고칠 수 없는 형식이에요. 파일에서 직접 바꿔 주세요.";
    case "symlink":
    case "unsupported-file":
        return "설정 파일을 안전하게 바꿀 수 없는 상태예요. 파일에서 직접 바꿔 주세요.";
    default: return "지금은 여기서 바꿀 수 없어요.";
    }
}

function failureText(code) {
    switch (code) {
    case "conflict": return "그 사이 설정 파일이 바뀌어서 그대로 두었어요. 지금 값을 다시 읽었어요.";
    case "busy": return "다른 변경이 아직 진행 중이에요. 잠시 뒤 다시 해 보세요.";
    case "config-rejected": return "컴포지터가 바뀐 설정을 받아들이지 않아서 바꾸지 않았어요.";
    case "reload-failed":
    case "reload-timeout": return "바꾼 설정을 적용하지 못해서 원래대로 두었어요.";
    case "compositor-unavailable": return "마시멜로 컴포지터를 찾지 못해서 바꾸지 않았어요.";
    case "restore-failed": return "원래 설정으로 되돌리지 못했어요. 설정 파일을 확인해 주세요.";
    case "safe-mode": return "안전 모드에서는 바꿀 수 없어요.";
    case "unsupported-layout":
    case "unsupported-file":
    case "symlink": return "설정 파일을 여기서 고칠 수 없어서 바꾸지 않았어요.";
    case "timeout": return "너무 오래 걸려서 결과를 확인하지 못했어요. 지금 값을 다시 읽었어요.";
    default: return "설정을 바꾸지 못했어요. 지금 값을 다시 읽었어요.";
    }
}

function outcomeText(result) {
    if (!result) return "";
    if (result.kind === "applied") return result.reload === "unchanged" ? "이미 그렇게 되어 있어요." : "바꿨어요.";
    if (result.kind === "failed") return failureText(result.error);
    return "";
}

// The small line under a row. A value the file states wrongly is said there.
function sourceNote(seen, key, note) {
    if (seen && seen.sources[key] === "invalid")
        return note ? note + " 파일에 적힌 값이 올바르지 않아요." : "파일에 적힌 값이 올바르지 않아요.";
    // The file can be changed, but not this setting's part of it.
    if (editable(seen) && seen.sources[key] === "unknown")
        return (note ? note + " " : "") + "설정 파일의 이 부분은 여기서 바꿀 수 없는 형식이에요. 파일에서 직접 바꿔 주세요.";
    return note || "";
}

// Milliseconds as the slider shows them: "끄기", "0.3초", "1초". A value the
// slider has no step for ("0.075초") is shown as it is.
function bounceLabel(amount) {
    const ms = bounceValue(amount);
    if (!(ms > 0)) return "끄기";
    return String(ms / 1000) + "초";
}

// The right end of the slider: one second, or further for a longer interval
// that is already in the file, so that value is not shown as something else.
function bounceMaximum(amount) {
    const ms = bounceValue(amount);
    if (!(ms > bounceSliderMax)) return bounceSliderMax;
    return Math.min(maxBounceMs, Math.ceil(ms / bounceStep) * bounceStep);
}

// The same two for slow keys.
function slowLabel(amount) {
    const ms = slowValue(amount);
    if (!(ms > 0)) return "끄기";
    return String(ms / 1000) + "초";
}

function slowMaximum(amount) {
    const ms = slowValue(amount);
    if (!(ms > slowSliderMax)) return slowSliderMax;
    return Math.min(maxSlowMs, Math.ceil(ms / slowStep) * slowStep);
}
