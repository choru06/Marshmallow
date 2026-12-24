// SPDX-License-Identifier: MIT
.pragma library

// What the mouse and touchpad card knows and says. Everything comes from one
// JSON line of standalone/pointer_settings.py; a line that is missing,
// malformed or at odds with itself is not used, and no value is guessed here.
//
// The settings are those of every device, or of one connected touchpad or
// mouse: a reply about one device names it (`device`) and lists the settings
// its own [[input_device]] entry states (`overrides`). Every other value in
// such a reply is the one every device has.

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

// The settings one device can have of its own (DEVICE_KEYS in pointer_settings.py).
// The gestures are the session's, not a device's.
var deviceKeys = ["natural_scroll", "tap_to_click", "disable_while_typing", "left_handed", "accel_speed",
                  "accel_profile"];
// The kinds of device the card offers (DEVICE_KINDS in pointer_settings.py).
var deviceKinds = ["touchpad", "mouse"];
// As long as the compositor lets an entry's name be (MAX_DEVICE_NAME_BYTES), and
// as many rows as it reports (MAX_DEVICE_ROWS).
var maxDeviceNameBytes = 256;
var maxDevices = 64;

const sources = ["config", "device", "default", "invalid", "unknown"];
// White space as the compositor trims it from a name (control characters are refused apart from this).
const edgeSpace = /^[ \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]|[ \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]$/;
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

function utf8Length(text) {
    let bytes = 0;
    for (let i = 0; i < text.length; ++i) {
        const unit = text.charCodeAt(i);
        if (unit < 0x80) bytes += 1;
        else if (unit < 0x800) bytes += 2;
        // Half of a pair: the two together take four bytes.
        else if (unit >= 0xd800 && unit <= 0xdfff) bytes += 2;
        else bytes += 3;
    }
    return bytes;
}

// A name an [[input_device]] entry can match exactly: the compositor trims a
// name, refuses control characters and keeps "*" for every device.
function validDeviceName(name) {
    if (typeof name !== "string" || name === "" || name === "*" || edgeSpace.test(name)) return false;
    for (let i = 0; i < name.length; ++i) {
        const unit = name.charCodeAt(i);
        if (unit < 0x20 || (unit >= 0x7f && unit <= 0x9f)) return false;
        // A half of a pair without its other half is not text.
        if (unit >= 0xd800 && unit <= 0xdbff) {
            const next = name.charCodeAt(i + 1);
            if (!(next >= 0xdc00 && next <= 0xdfff)) return false;
            ++i;
        } else if (unit >= 0xdc00 && unit <= 0xdfff) return false;
    }
    return utf8Length(name) <= maxDeviceNameBytes;
}

// {values, sources, revision} of a reply, or null. Every setting has to be
// there with a value of its own kind. A reply about one device also has
// {device, overrides}.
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
    const seen = {values: values, sources: from, revision: value.revision};
    if (value.device === undefined && value.overrides === undefined) return seen;
    if (!validDeviceName(value.device) || !Array.isArray(value.overrides)) return null;
    const own = deviceKeys.filter(key => value.overrides.indexOf(key) >= 0);
    // Each of its settings once, and nothing that is not one.
    if (own.length !== value.overrides.length) return null;
    seen.device = value.device;
    seen.overrides = own;
    return seen;
}

// The device a reply is about; "" is every device.
function deviceOf(seen) {
    return seen && typeof seen.device === "string" ? seen.device : "";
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
    const next = {values: event.snapshot.values, sources: event.snapshot.sources, revision: event.snapshot.revision,
                  writable: seen.writable, reason: seen.reason, accepted: seen.accepted};
    if (deviceOf(event.snapshot) !== "") {
        next.device = event.snapshot.device;
        next.overrides = event.snapshot.overrides;
    }
    return next;
}

function roundedSpeed(amount) {
    // Two decimals, as the helper writes it; never "-0".
    return Math.round(Math.max(-1, Math.min(1, amount)) * 100) / 100 + 0;
}

// One setting as a request, or null when it is not a change worth asking for.
function change(seen, key, value) {
    if (!editable(seen) || keys.indexOf(key) < 0) return null;
    if (deviceOf(seen) !== "" && deviceKeys.indexOf(key) < 0) return null;
    if (key === "accel_speed") {
        if (typeof value !== "number" || !Number.isFinite(value)) return null;
        value = roundedSpeed(value);
    }
    if (!validValue(key, value)) return null;
    // A value the file does not state yet is still worth writing down. For one
    // device "states" is its own entry or, when it has none for this setting,
    // what every device has: the same value there is nothing to set apart.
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

// True while "이 기기 설정 지우기" would remove something.
function hasOverrides(seen) {
    return deviceOf(seen) !== "" && seen.overrides.length > 0;
}

// argv for one run of the helper, or null. `device` is the name of one
// device; without it the settings of every device are meant. For one device
// `reset` removes what its entry states.
function command(script, verb, request, revision, device) {
    if (typeof script !== "string" || script === "" || script.indexOf("\0") >= 0) return null;
    const base = ["python3", "-B", script];
    const one = device !== undefined && device !== null && device !== "";
    if (one && !validDeviceName(device)) return null;
    if (verb === "devices") return one ? null : base.concat(["devices"]);
    const target = one ? ["--device", device] : [];
    if (verb === "get") return base.concat(["get"], target);
    if (!validRevision(revision)) return null;
    // --interactive: a change that could leave the pointer unusable waits for "유지".
    const tail = ["--expected", revision, "--interactive"].concat(target);
    if (verb === "reset") return base.concat(["reset"], tail);
    if (verb !== "set" || !plainObject(request)) return null;
    const names = Object.keys(request);
    if (!names.length || names.some(key => !validValue(key, request[key]))) return null;
    if (one && names.some(key => deviceKeys.indexOf(key) < 0)) return null;
    return base.concat(["set", JSON.stringify(request)], tail);
}

// The connected touchpads and mice of a `devices` reply, or null when the
// reply does not say which there are: no compositor to ask, one that does not
// know the request (the helper gives a reason then), or a line that is not
// the helper's.
function deviceList(value) {
    if (!plainObject(value) || value.ok !== true || value.reason !== "" || !Array.isArray(value.devices)
            || value.devices.length > maxDevices) return null;
    const list = [], names = {};
    for (let i = 0; i < value.devices.length; ++i) {
        const row = value.devices[i];
        if (!plainObject(row) || !validDeviceName(row.name) || names["=" + row.name] === true
                || deviceKinds.indexOf(row.kind) < 0 || !Array.isArray(row.supports)
                || typeof row.configured !== "boolean") return null;
        const supports = deviceKeys.filter(key => row.supports.indexOf(key) >= 0);
        if (supports.length !== row.supports.length) return null;
        names["=" + row.name] = true;
        list.push({name: row.name, kind: row.kind, supports: supports, configured: row.configured});
    }
    return list;
}

function sameDevices(a, b) {
    return Array.isArray(a) && Array.isArray(b) && JSON.stringify(a) === JSON.stringify(b);
}

// The row of one connected device, or null.
function deviceNamed(list, name) {
    if (!Array.isArray(list) || typeof name !== "string" || name === "") return null;
    for (let i = 0; i < list.length; ++i)
        if (list[i].name === name) return list[i];
    return null;
}

// The settings shown for `name`: all of them for every device (""), and for
// one device those it can take. A device that is not listed any more keeps
// its rows until the card has gone back to every device.
function offeredKeys(list, name) {
    if (typeof name !== "string" || name === "") return keys.slice();
    const row = deviceNamed(list, name);
    return row ? deviceKeys.filter(key => row.supports.indexOf(key) >= 0) : deviceKeys.slice();
}

function kindText(kind) {
    return kind === "touchpad" ? "터치패드" : kind === "mouse" ? "마우스" : "";
}

// The choices of the device list: every device first (the row without a name).
function choices(list) {
    return [{name: "", kind: ""}].concat(Array.isArray(list) ? list : []);
}

// One choice: what the device is in plain words, then its name.
function choiceText(row) {
    return row && row.name ? kindText(row.kind) + " · " + row.name : "모든 기기";
}

function choiceLabel(row) {
    return row && row.name ? kindText(row.kind) + ", " + row.name : "모든 기기";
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
        if (deviceOf(seen) !== "")
            return "설정 파일에서 이 기기 부분이 여기서 고칠 수 없는 형식이에요. 파일에서 직접 바꿔 주세요.";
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

// For one device: whether the setting is its own or the one every device has.
// "" while the settings of every device are shown.
function followText(seen, key) {
    if (deviceOf(seen) === "") return "";
    return seen.overrides.indexOf(key) >= 0 ? "이 기기에만 따로 정했어요" : "모든 기기 설정을 따라요";
}

// The small line under a switch: what it does or, for one device, whose
// setting it follows.
function rowNote(seen, key, note) {
    const follow = followText(seen, key);
    return sourceNote(seen, key, follow !== "" ? follow + "." : note);
}

// The same for a row that has only a title.
function rowTitle(seen, key, title) {
    const follow = followText(seen, key);
    return follow !== "" ? title + " · " + follow : title;
}

// One line for every setting the file does not state: the compositor leaves
// those to each device, so what is shown for them is the usual value only.
// `shown` are the settings on screen; all of them when it is left out.
function unsetNote(seen, shown) {
    const listed = Array.isArray(shown) ? shown : keys;
    if (!seen || !listed.some(key => seen.sources[key] === "device")) return "";
    return "아직 정하지 않은 항목은 기기마다 정해진 대로 동작해서, 여기 보이는 값과 다를 수 있어요.";
}

// Who a change reaches, under the controls.
function scopeNote(seen, list) {
    if (deviceOf(seen) !== "")
        return "이 기기에만 적용돼요. 따로 정하지 않은 항목은 모든 기기 설정을 따르고, 이 기기에 없는 기능은 보이지 않아요.";
    const base = "연결된 마우스와 터치패드에 모두 같이 적용돼요. 기기가 지원하지 않는 항목은 바뀌지 않아요.";
    return Array.isArray(list) && list.some(row => row.configured === true)
        ? base + " 따로 정해 둔 기기에는 그 기기의 설정이 먼저 적용돼요." : base;
}

// -1..1 as the slider shows it: "보통", "+35%", "-80%".
function speedLabel(amount) {
    const percent = Math.round(amount * 100);
    return percent === 0 ? "보통" : (percent > 0 ? "+" : "") + percent + "%";
}
