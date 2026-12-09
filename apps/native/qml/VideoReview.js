.pragma library

var minimumLoop = 500;
var maxDelay = 10000;

function validPosition(value, duration) {
    return Number.isSafeInteger(value) && Number.isSafeInteger(duration)
        && duration > 0 && value >= 0 && value <= duration;
}

function validLoop(start, end, duration) {
    return validPosition(start, duration) && validPosition(end, duration)
        && end - start >= minimumLoop;
}

function outside(position, start, end, duration) {
    return validLoop(start, end, duration) && validPosition(position, duration)
        && (position < start || position >= end);
}

function changeDelay(delay, delta) {
    if (!Number.isSafeInteger(delay) || !Number.isSafeInteger(delta)) return 0;
    return Math.max(-maxDelay, Math.min(maxDelay, delay + delta));
}

function subtitlePosition(position, delay) {
    if (!Number.isSafeInteger(position) || position < 0 || !Number.isSafeInteger(delay)
            || Math.abs(delay) > maxDelay) return -1;
    return position - delay;
}


function parseTimecode(text, duration) {
    if (typeof text !== "string" || text.length > 16) return -1;
    // Two fields mean elapsed minutes; three fields use clock minutes.
    const match = /^(?:(\d{1,3}):)?(\d{1,5}):([0-5]\d)(?:\.(\d{1,3}))?$/.exec(text.trim());
    if (!match || (match[1] !== undefined && !/^[0-5]?\d$/.test(match[2]))) return -1;
    const ms = (Number(match[1] || 0)*3600 + Number(match[2])*60 + Number(match[3]))*1000
        + Number((match[4] || "").padEnd(3, "0"));
    return validPosition(ms, duration) ? ms : -1;
}

function insertMarker(markers, position, duration, label) {
    if (!validPosition(position, duration) || typeof label !== "string" || label.length > 80
        || !label.trim() || markers.length >= 128 || markers.some(m => m.position === position)) return null;
    return markers.concat([{position:position,label:label.trim()}]).sort((a,b) => a.position-b.position);
}

// Keep the review workspace bound to the clip being annotated. A loop
// remains authoritative; closing the review is not an implicit next action.
function endAction(loopActive, autoNext, hasNext, reviewing) {
    if (loopActive) return "loop";
    if (!autoNext || !hasNext) return "finished";
    return reviewing ? "hold" : "next";
}
