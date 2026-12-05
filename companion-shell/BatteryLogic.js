.pragma library

// Only validated readings may influence the status chip or graphics quality.
// In standalone sessions the daemon's explicit null means no system battery;
// a missing/failed daemon record falls back to the optional QML service.
function valid(value) {
    return !!value && value.present === true && typeof value.plugged === "boolean"
        && Number.isInteger(value.percent) && value.percent >= 0 && value.percent <= 100;
}
function copy(value) {
    return {present: true, plugged: value.plugged, percent: value.percent};
}
function reading(native, daemon) {
    if (daemon === null) return null;
    if (valid(daemon)) return copy(daemon);
    return valid(native) ? copy(native) : null;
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
