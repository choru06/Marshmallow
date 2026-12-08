.pragma library

// Only validated readings may influence the status chip or graphics quality.
// In standalone sessions the daemon's explicit null means no system battery;
// a missing/failed daemon record falls back to the optional QML service.
function valid(value) {
    return !!value && value.present === true && typeof value.plugged === "boolean"
        && Number.isInteger(value.percent) && value.percent >= 0 && value.percent <= 100;
}
function estimateMinutes(seconds) {
    return Number.isSafeInteger(seconds) && seconds > 0 && seconds <= 604800 ? Math.ceil(seconds / 60) : 0;
}
// Runtime estimates are advisory and must come from the same observed
// discharging reading, never a charging estimate or an unknown state.
function dischargeSeconds(value) {
    return valid(value) && !value.plugged && value.state === "discharging"
        && estimateMinutes(value.remainingSeconds) ? value.remainingSeconds : 0;
}
function runtimeLevel(value) {
    const seconds = dischargeSeconds(value);
    return seconds > 0 && seconds <= 180 ? 2 : seconds > 0 && seconds <= 600 ? 1 : 0;
}
function percentageLevel(value) {
    return valid(value) && !value.plugged
        ? value.percent <= 5 ? 2 : value.percent <= 20 ? 1 : 0 : 0;
}
function warningLevel(value) {
    return Math.max(percentageLevel(value), runtimeLevel(value));
}
function copy(value) {
    const result = {present: true, plugged: value.plugged, percent: value.percent};
    const states = value.plugged ? ["charging", "full", "pending-charge"] : ["discharging", "empty", "pending-discharge"];
    if (states.includes(value.state)) {
        result.state = value.state;
        if ((value.state === "charging" || value.state === "discharging") && estimateMinutes(value.remainingSeconds))
            result.remainingSeconds = value.remainingSeconds;
    }
    return result;
}
// Quickshell exposes the UPower Device.State enum (0 = unknown, 1–6 =
// charging through pending discharge) and separate estimates in seconds.
// Translate at the provider boundary, then apply the same validation as the
// daemon. Never merge fields from two different providers.
function nativeReading(value) {
    if (!Object.prototype.hasOwnProperty.call(value, "deviceState")) return copy(value);
    const states = ["", "charging", "discharging", "empty", "full", "pending-charge", "pending-discharge"];
    const state = Number.isInteger(value.deviceState) ? states[value.deviceState] : undefined;
    const remainingSeconds = state === "charging" ? value.timeToFull
        : state === "discharging" ? value.timeToEmpty : undefined;
    return copy({present: value.present, plugged: value.plugged, percent: value.percent,
        state: state, remainingSeconds: remainingSeconds});
}
function reading(native, daemon) {
    if (daemon === null) return null;
    if (valid(daemon)) return copy(daemon);
    return valid(native) ? nativeReading(native) : null;
}

// One full sentence for screen readers ("배터리 42%, 충전 중"); the chip itself
// shows only the number. Warning wording follows the same 20%/5% thresholds.
function spokenSummary(value) {
    if (!valid(value)) return "";
    let state;
    if (value.plugged) {
        state = value.state === "charging" ? "충전 중" : value.state === "full" ? "충전 완료"
            : value.state === "pending-charge" ? "충전 대기" : "전원 연결됨";
    } else {
        state = warningLevel(value) === 2 ? "배터리 매우 부족" : warningLevel(value) === 1 ? "배터리 부족" : "배터리 사용 중";
    }
    return "배터리 " + value.percent + "%, " + state;
}

// A quick-control presentation is derived only from the current reading.
function presentation(value) {
    if (!valid(value)) return null;
    const result = copy(value);
    result.minutes = estimateMinutes(result.remainingSeconds);
    result.low = warningLevel(result) > 0;
    return result;
}

// A fixed gauge can only display a validated system battery reading. Share the
// same runtime/percentage warning with the summary and the control center.
function indicator(value) {
    if (!valid(value)) return null;
    return {fraction: value.percent / 100, plugged: value.plugged, warningLevel: warningLevel(value)};
}

function estimateParts(value) {
    if (!valid(value) || (value.plugged ? value.state !== "charging" : value.state !== "discharging"))
        return null;
    const minutes = estimateMinutes(value.remainingSeconds);
    return minutes ? {hours: Math.floor(minutes / 60), minutes: minutes % 60, charging: value.plugged} : null;
}

function estimateLabel(value) {
    const parts = estimateParts(value);
    if (!parts) return "";
    const {hours, minutes} = parts;
    // Retain the translation context of the existing Control Center strings.
    const duration = hours && minutes ? qsTranslate("Controls", "%1시간 %2분").arg(hours).arg(minutes)
        : hours ? qsTranslate("Controls", "%1시간").arg(hours) : qsTranslate("Controls", "%1분").arg(minutes);
    return parts.charging ? qsTranslate("Controls", "완충까지 약 %1").arg(duration)
        : qsTranslate("Controls", "약 %1 사용 가능").arg(duration);
}

function initial() { return {stage: 0, timeStage: 0, plugged: null}; }

// One shared escalation for percent and runtime warnings. Independently
// re-arm percentage at 25% and runtime at 15 minutes (or on external power).
// Unknown estimates must not re-arm a warning after a telemetry dropout.
function advance(previous, value) {
    let stage = previous.stage;
    let timeStage = previous.timeStage || 0;
    if (!valid(value)) return {history: {stage: stage, timeStage: timeStage, plugged: null}, event: ""};
    const prior = Math.max(stage, timeStage);
    let event = "";
    if (value.plugged || value.percent >= 25) stage = 0;
    const seconds = dischargeSeconds(value);
    if (value.plugged || seconds >= 900) timeStage = 0;
    if (!value.plugged) {
        stage = Math.max(stage, percentageLevel(value));
        timeStage = Math.max(timeStage, runtimeLevel(value));
        const next = Math.max(stage, timeStage);
        if (next > prior) event = next === 2 ? "critical" : "low";
    }
    if (!event && previous.plugged !== null && previous.plugged !== value.plugged)
        event = value.plugged ? "plugged" : "unplugged";
    return {history: {stage: stage, timeStage: timeStage, plugged: value.plugged}, event: event};
}
