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
function reading(native, daemon) {
    if (daemon === null) return null;
    if (valid(daemon)) return copy(daemon);
    return valid(native) ? copy(native) : null;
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
        state = value.percent <= 5 ? "배터리 매우 부족" : value.percent <= 20 ? "배터리 부족" : "배터리 사용 중";
    }
    return "배터리 " + value.percent + "%, " + state;
}

// A quick-control presentation is derived only from the current reading.
function presentation(value) {
    if (!valid(value)) return null;
    const result = copy(value);
    result.minutes = estimateMinutes(result.remainingSeconds);
    result.low = !result.plugged && result.percent <= 20;
    return result;
}

// Draw only from a validated system battery, not a peripheral or unknown level.
function gauge(value) {
    return valid(value) ? {fraction:value.percent / 100, externalPower:value.plugged,
        low:!value.plugged && value.percent <= 20} : null;
}
function estimateParts(value) {
    const data = presentation(value);
    return data && data.minutes ? {hours:Math.floor(data.minutes / 60), minutes:data.minutes % 60,
        charging:data.state === "charging"} : null;
}
function estimateLabel(value) {
    const parts = estimateParts(value);
    if (!parts) return "";
    const duration = [parts.hours ? parts.hours + "시간" : "", parts.minutes ? parts.minutes + "분" : ""].filter(Boolean).join(" ");
    return parts.charging ? "완충까지 약 " + duration : "약 " + duration + " 사용 가능";
}
function detailSummary(value) {
    const summary = spokenSummary(value);
    const estimate = estimateLabel(value);
    return estimate ? summary + ", " + estimate : summary;
}

function initial() { return {stage: 0, plugged: null}; }

// One discharge cycle, not one warning per screen or per percentage update.
// Unknown readings cannot reset the warning latch or imply a power transition.
function advance(previous, value) {
    if (!valid(value)) return {history: {stage: previous.stage, plugged: null}, event: ""};
    let stage = previous.stage;
    let event = "";
    if (value.plugged || value.percent >= 25) stage = 0;
    if (!value.plugged) {
        const next = value.percent <= 5 ? 2 : value.percent <= 20 ? 1 : 0;
        if (next > stage) {
            stage = next;
            event = next === 2 ? "critical" : "low";
        }
    }
    if (!event && previous.plugged !== null && previous.plugged !== value.plugged)
        event = value.plugged ? "plugged" : "unplugged";
    return {history: {stage: stage, plugged: value.plugged}, event: event};
}
