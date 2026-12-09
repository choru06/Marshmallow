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


// Copy a bounded plain-text handoff, not a path, command, subtitle, or
// implicit persistence operation. Escape line/control/bidi separators so
// an untrusted filename or label cannot manufacture an extra marker line.
function reviewField(value) {
    return value.replace(/\\/g, "\\\\")
        .replace(/[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069]/g,
            ch => "\\u" + ch.charCodeAt(0).toString(16).padStart(4,"0"));
}
function markerTimecode(position) {
    const seconds = Math.floor(position / 1000);
    const pad = (n,width) => String(n).padStart(width,"0");
    return pad(Math.floor(seconds / 3600),2) + ":" + pad(Math.floor(seconds / 60)%60,2)
        + ":" + pad(seconds%60,2) + "." + pad(position%1000,3);
}
function markerReport(name, markers) {
    if (typeof name !== "string" || !name.length || name.length > 255 || name.includes("/")
            || !Array.isArray(markers) || !markers.length || markers.length > 128) return "";
    const lines = ["영상: " + reviewField(name), "검토 마커 " + markers.length + "개"];
    let previous = -1;
    for (const marker of markers) {
        if (!marker || !Number.isSafeInteger(marker.position) || marker.position <= previous
                || typeof marker.label !== "string" || marker.label.length > 80 || !marker.label.trim()) return "";
        previous = marker.position;
        lines.push(markerTimecode(marker.position) + "\t" + reviewField(marker.label));
    }
    const report = lines.join("\n");
    return report.length <= 65536 ? report : "";
}
// A held copy gesture belongs to this clip generation and exact payload.
function sameMarkerReport(pressed, current) {
    return !!pressed && !!current && !!current.text && pressed.generation === current.generation
        && pressed.index === current.index && pressed.text === current.text;
}

// A marker is identified by its position and label, not its delegate index.
function markerIntent(markers, marker, generation, revision, action) {
    if (!Array.isArray(markers) || !marker || !Number.isSafeInteger(generation)
            || !Number.isSafeInteger(revision) || !["seek","remove"].includes(action)) return null;
    const matches = markers.filter(m => m && m.position === marker.position && m.label === marker.label);
    if (matches.length !== 1 || !Number.isSafeInteger(marker.position) || marker.position < 0
            || typeof marker.label !== "string" || !marker.label.trim() || marker.label.length > 80) return null;
    return {generation, revision, position:marker.position, label:marker.label, action};
}
function sameMarkerIntent(a,b) {
    return !!a && !!b && a.generation === b.generation && a.revision === b.revision
        && a.position === b.position && a.label === b.label && a.action === b.action;
}

// Strict neighbours: no wrap, skip markers outside the current duration.
// A position exactly on a marker goes to its next/previous neighbour.
function adjacentMarker(markers, position, duration, direction) {
    if (!Array.isArray(markers) || !validPosition(position,duration)
            || (direction !== -1 && direction !== 1)) return null;
    let result = null;
    for (const m of markers) {
        if (!m || !validPosition(m.position,duration) || (m.position-position)*direction <= 0) continue;
        if (!result || (m.position-result.position)*direction < 0) result = m;
    }
    return result;
}
