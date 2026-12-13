// SPDX-License-Identifier: MIT
.pragma library

// What the mouse and touchpad card knows and says. Everything comes from one
// JSON line of standalone/pointer_settings.py; a line that is missing,
// malformed or at odds with itself is not used, and no value is guessed here.

// Read from QML and the tests, so these are `var`.
// The order the helper keeps too (KEYS in pointer_settings.py).
var keys = ["touchpad_gestures", "natural_scroll", "tap_to_click", "disable_while_typing",
            "left_handed", "accel_speed", "accel_profile"];
// What "기본값으로" writes (DEFAULTS in pointer_settings.py).
var defaults = {touchpad_gestures: true, natural_scroll: true, tap_to_click: true, disable_while_typing: true,
                left_handed: false, accel_speed: 0, accel_profile: "adaptive"};
var profiles = ["adaptive", "flat"];
var speedStep = 0.05;
// How long a risky change waits for "유지" (CONFIRM_SECONDS in pointer_settings.py).
var confirmSeconds = 10;

const sources = ["config", "device", "default", "invalid", "unknown"];
const guards = ["left_handed", "tap_to_click", "accel_speed", "accel_profile"];
const events = ["applied", "pending", "kept", "reverted", "failed"];

function plainObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}

function validValue(key, value) {
    if (key === "accel_speed") return typeof value === "number" && Number.isFinite(value) && value >= -1 && value <= 1;
    if (key === "accel_profile") return profiles.indexOf(value) >= 0;
    return keys.indexOf(key) >= 0 && typeof value === "boolean";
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

// What is known after an event that carries a snapshot.
function merged(seen, event) {
    if (!seen || !event || !event.snapshot) return seen;
    return {values: event.snapshot.values, sources: event.snapshot.sources, revision: event.snapshot.revision,
            writable: seen.writable, reason: seen.reason, accepted: seen.accepted};
}

function roundedSpeed(amount) {
    // Two decimals, as the helper writes it; never "-0".
    return Math.round(Math.max(-1, Math.min(1, amount)) * 100) / 100 + 0;
}

// One setting as a request, or null when it is not a change worth asking for.
function change(seen, key, value) {
    if (!editable(seen) || keys.indexOf(key) < 0) return null;
    if (key === "accel_speed") {
        if (typeof value !== "number" || !Number.isFinite(value)) return null;
        value = roundedSpeed(value);
    }
    if (!validValue(key, value)) return null;
    // A value the file does not state yet is still worth writing down.
    if (seen.values[key] === value && seen.sources[key] === "config") return null;
    const request = {};
    request[key] = value;
    return request;
}

// True while "기본값으로" would change something.
function differs(seen) {
    if (!seen) return false;
    return keys.some(key => seen.values[key] !== defaults[key] || seen.sources[key] !== "config");
}

// argv for one run of the helper, or null.
function command(script, verb, request, revision) {
    if (typeof script !== "string" || script === "" || script.indexOf("\0") >= 0) return null;
    const base = ["python3", "-B", script];
    if (verb === "get") return base.concat(["get"]);
    if (!validRevision(revision)) return null;
    // --interactive: a change that could leave the pointer unusable waits for "유지".
    const tail = ["--expected", revision, "--interactive"];
    if (verb === "reset") return base.concat(["reset"], tail);
    if (verb !== "set" || !plainObject(request)) return null;
    const names = Object.keys(request);
    if (!names.length || names.some(key => !validValue(key, request[key]))) return null;
    return base.concat(["set", JSON.stringify(request)], tail);
}

// One line the helper printed during `set` or `reset`, or null.
function event(line) {
    if (typeof line !== "string" || line.length > 4096) return null;
    let value = null;
    try { value = JSON.parse(line); } catch (_) { return null; }
    if (!plainObject(value) || events.indexOf(value.event) < 0) return null;
    if (value.event === "failed") {
        if (value.ok !== false || typeof value.error !== "string" || !/^[a-z-]{1,40}$/.test(value.error)) return null;
        return {kind: "failed", error: value.error};
    }
    const seen = snapshot(value);
    if (value.ok !== true || !seen || !validRevision(seen.revision)) return null;
    const result = {kind: value.event, snapshot: seen};
    if (value.event === "pending") {
        if (value.seconds !== confirmSeconds || !Array.isArray(value.guard) || !value.guard.length
                || value.guard.some(name => guards.indexOf(name) < 0)) return null;
        result.seconds = value.seconds;
        result.guard = value.guard.slice();
    } else if (value.event === "reverted") {
        result.asked = value.cause === "requested";
    }
    return result;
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
        return "설정 파일의 마우스·터치패드 부분이 여기서 고칠 수 없는 형식이에요. 파일에서 직접 바꿔 주세요.";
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
    case "revert-failed":
    case "restore-failed": return "원래 설정으로 되돌리지 못했어요. 설정 파일을 확인해 주세요.";
    case "safe-mode": return "안전 모드에서는 바꿀 수 없어요.";
    case "unsupported-layout":
    case "unsupported-file":
    case "symlink": return "설정 파일을 여기서 고칠 수 없어서 바꾸지 않았어요.";
    default: return "설정을 바꾸지 못했어요. 지금 값을 다시 읽었어요.";
    }
}

// What a pending change did, for the confirmation line.
function guardText(guard) {
    if (!Array.isArray(guard) || !guard.length) return "설정을 바꿨어요.";
    if (guard.indexOf("left_handed") >= 0) return "마우스 좌우 버튼을 바꿨어요.";
    if (guard.indexOf("tap_to_click") >= 0) return "탭으로 클릭을 껐어요.";
    return "포인터 속도를 크게 바꿨어요.";
}

function outcomeText(result) {
    if (!result) return "";
    if (result.kind === "applied") return "바꿨어요.";
    if (result.kind === "kept") return "바꾼 설정을 유지했어요.";
    if (result.kind === "reverted")
        return result.asked ? "원래 설정으로 되돌렸어요." : "유지를 누르지 않아 원래 설정으로 되돌렸어요.";
    if (result.kind === "failed") return failureText(result.error);
    return "";
}

// The small line under a row. A value the file states wrongly is said there.
function sourceNote(seen, key, note) {
    if (seen && seen.sources[key] === "invalid")
        return note ? note + " 파일에 적힌 값이 올바르지 않아요." : "파일에 적힌 값이 올바르지 않아요.";
    return note || "";
}

// One line for every setting the file does not state: the compositor leaves
// those to each device, so what is shown for them is the usual value only.
function unsetNote(seen) {
    if (!seen || !keys.some(key => seen.sources[key] === "device")) return "";
    return "아직 정하지 않은 항목은 기기마다 정해진 대로 동작해서, 여기 보이는 값과 다를 수 있어요.";
}

// -1..1 as the slider shows it: "보통", "+35%", "-80%".
function speedLabel(amount) {
    const percent = Math.round(amount * 100);
    return percent === 0 ? "보통" : (percent > 0 ? "+" : "") + percent + "%";
}
