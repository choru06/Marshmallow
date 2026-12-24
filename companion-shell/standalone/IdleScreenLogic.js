// SPDX-License-Identifier: MIT
.pragma library

// Idle dim and screen-off times per power source (essentials row 09).
// Pure policy: which times apply, in which order, and what the shell asks
// the display to do when an idle stage begins or ends. No timers here.

var choices = [0, 1, 2, 5, 10, 15, 30];
// Matches the auto-lock choices in SettingsSchema.normalize.
var lockChoices = [0, 5, 10, 15, 30];
// Conservative: a plugged-in desk keeps the picture longer than a laptop on
// battery, and the screen never goes dark before it has been dimmed a while.
var defaults = {ac: {dim: 5, off: 10}, battery: {dim: 2, off: 5}};
var keys = {
    ac: {dim: "idleDimAcMinutes", off: "idleOffAcMinutes"},
    battery: {dim: "idleDimBatteryMinutes", off: "idleOffBatteryMinutes"}
};
var stageNames = {dim: "어둡게", off: "화면 끄기", lock: "잠금"};

function valid(minutes) {
    return Number.isInteger(minutes) && choices.indexOf(minutes) >= 0;
}
function source(onBattery) {
    return onBattery === true ? "battery" : "ac";
}
function label(minutes) {
    return minutes === 0 ? "안 함" : minutes + "분";
}
// A missing or damaged value falls back to the default for that source;
// 0 ("안 함") is a valid choice and is kept.
function stored(values, from, stage) {
    var value = values && typeof values === "object" ? values[keys[from][stage]] : undefined;
    return valid(value) ? value : defaults[from][stage];
}
function profile(values, onBattery) {
    var from = source(onBattery);
    return {source: from, dim: stored(values, from, "dim"), off: stored(values, from, "off")};
}

// The effective order of dim, screen off and the existing auto-lock. The
// lock time is shown, never changed. Dimming at or after screen off is
// pointless, so it is skipped; without output power control there is no
// screen-off stage.
function schedule(dim, off, lock, offSupported) {
    var plan = {dim: valid(dim) ? dim : 0, off: valid(off) ? off : 0,
        lock: Number.isInteger(lock) && lockChoices.indexOf(lock) >= 0 ? lock : 0,
        dimSkipped: false, offUnsupported: false, steps: []};
    if (plan.off > 0 && offSupported !== true) {
        plan.offUnsupported = true;
        plan.off = 0;
    }
    if (plan.dim > 0 && plan.off > 0 && plan.dim >= plan.off) {
        plan.dimSkipped = true;
        plan.dim = 0;
    }
    var order = ["dim", "off", "lock"];
    order.forEach(function (kind) {
        if (plan[kind] > 0) plan.steps.push({kind: kind, minutes: plan[kind]});
    });
    // Stable for equal times: dim, then off, then lock.
    plan.steps.sort(function (a, b) {
        return a.minutes - b.minutes || order.indexOf(a.kind) - order.indexOf(b.kind);
    });
    return plan;
}
function summary(plan) {
    if (!plan || plan.steps.length === 0) return "사용하지 않아도 화면을 그대로 둡니다.";
    return plan.steps.map(function (step) {
        return step.minutes + "분 뒤 " + stageNames[step.kind];
    }).join(" → ");
}
function notes(plan) {
    var result = [];
    if (!plan) return result;
    if (plan.dimSkipped) result.push("화면이 먼저 꺼지므로 어둡게 단계는 건너뜁니다.");
    if (plan.offUnsupported) result.push("이 화면에서는 화면 끄기를 쓸 수 없어 어둡게만 합니다.");
    if (plan.lock > 0 && plan.dim > 0 && plan.lock <= plan.dim)
        result.push("잠금이 먼저 걸리면 잠금 화면에서는 어둡게 단계가 보이지 않습니다.");
    return result;
}

// What the screen should look like now. Screen off wins over dim; anything
// that stops watching (keep-awake, a session change, the setting) wakes it.
function phase(input) {
    if (!input || input.watching !== true) return "awake";
    if (input.off > 0 && input.offIdle === true) return "off";
    if (input.dim > 0 && input.dimIdle === true) return "dim";
    return "awake";
}
// The one display request for a phase change. "off" once per idle period;
// "on" only if this shell turned the outputs off (owesWake), because input
// already wakes them in the compositor and a stray "on" is never needed.
function powerRequest(state) {
    if (!state || state.supported !== true || state.busy === true) return "";
    if (state.phase === "off") return state.owesWake !== true && state.attempted !== true ? "off" : "";
    return state.owesWake === true ? "on" : "";
}
