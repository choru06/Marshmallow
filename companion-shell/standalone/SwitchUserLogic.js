// SPDX-License-Identifier: MIT
.pragma library

// 사용자 전환 (docs/NATIVE-SESSION-ESSENTIALS.ko.md 63). The daemon's
// `session switch-user --check` says whether the display manager can show its
// login screen beside this session ({available, manager, localSession,
// locker}). The verb locks first: with the Marshmallow lock the shell locks
// itself and asks `switch-user-locked SHELL --confirm`; otherwise the daemon
// starts swaylock for `switch-user --confirm`. Only exact booleans count.

// The reading of one --check reply: "ready" or why the button is hidden.
function state(result, nativeLock) {
    if (!result || result.ok !== true || !result.value || typeof result.value !== "object") return "unknown";
    const value = result.value;
    if (value.localSession !== true) return value.localSession === false ? "not-local" : "unknown";
    if (value.available !== true) return value.available === false ? "no-display-manager" : "unknown";
    // The daemon's own swaylock, or the shell's lock when it is the provider.
    return nativeLock === true || value.locker === true ? "ready" : "no-lock";
}

var reasons = {
    "ready": "사용 가능",
    "not-local": "숨김 · 이 세션이 활성 로컬 세션이 아닙니다",
    "no-display-manager": "숨김 · 사용자 전환을 지원하는 로그인 관리자(GDM·LightDM·SDDM)를 찾지 못했습니다",
    "no-lock": "숨김 · 사용할 수 있는 잠금 도구가 없습니다",
    "unknown": "숨김 · 확인하지 못했습니다"
};

// The session actions with "switch-user" added only when it can be done.
function offeredActions(actions, result, nativeLock) {
    const list = Array.isArray(actions) ? actions.filter(name => typeof name === "string" && name !== "switch-user") : [];
    if (state(result, nativeLock) === "ready") list.push("switch-user");
    return list;
}

// One row for 연결 상태 점검: why the button is shown or hidden. A failed
// check keeps the daemon's own Korean message.
function diagnosticRow(result, nativeLock) {
    const current = state(result, nativeLock);
    const message = result && result.ok === false && typeof result.message === "string" && result.message !== ""
        ? "숨김 · " + result.message : "";
    return {label: "사용자 전환", value: current === "unknown" && message ? message : reasons[current]};
}

function validPath(value) { return typeof value === "string" && value !== "" && value.indexOf("\0") < 0; }

// The read-only availability request.
function checkCommand(daemon) {
    return validPath(daemon) ? [daemon, "--helper", "session", "switch-user", "--check"] : null;
}

// The confirmed request: after the shell's own secure lock, or with swaylock.
function command(daemon, shell, shellLocked) {
    if (!validPath(daemon)) return null;
    if (shellLocked !== true) return [daemon, "--helper", "session", "switch-user", "--confirm"];
    return validPath(shell) ? [daemon, "--helper", "session", "switch-user-locked", shell, "--confirm"] : null;
}

var failures = {
    "lock-unavailable": "사용할 수 있는 잠금 도구가 없어 사용자를 전환하지 않았습니다.",
    "switch-user-unchecked": "사용자 전환 경로를 확인하지 못했습니다.",
    "switch-user-unavailable": "현재 로컬 세션을 확인하지 못해 사용자를 전환하지 않았습니다.",
    "switch-user-unsupported": "이 시스템의 로그인 관리자에서 사용자 전환 경로를 찾지 못해 잠그거나 전환하지 않았습니다.",
    "switch-user-lock-unconfirmed": "화면 잠금을 확인하지 못해 사용자를 전환하지 않았습니다.",
    "switch-user-changed": "잠그는 동안 세션이나 로그인 관리자가 바뀌어 전환하지 않았습니다. 화면은 잠긴 채로 남습니다.",
    "switch-user-failed": "로그인 관리자가 로그인 화면 전환을 거절했습니다. 화면은 잠긴 채로 남습니다.",
    "switch-user-unconfirmed": "로그인 화면 전환 요청을 확인하지 못했습니다. 화면은 잠긴 채로 남습니다."
};

// The helper's own Korean message first; never a retry.
function failureMessage(result) {
    if (result && typeof result.message === "string" && result.message !== "") return result.message;
    const code = result && typeof result.error === "string" ? result.error : "";
    return Object.prototype.hasOwnProperty.call(failures, code) ? failures[code]
        : "사용자를 전환하지 못했습니다. 화면이 잠겼는지 확인하세요.";
}

// After these answers the button may no longer apply: read --check again
// (never the action) so that it hides with its reason.
var stale = ["lock-unavailable", "switch-user-unchecked", "switch-user-unavailable", "switch-user-unsupported", "switch-user-changed"];
function refreshAfter(result) {
    return !!result && result.ok !== true && stale.indexOf(result.error) >= 0;
}
