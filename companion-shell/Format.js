.pragma library

// Shared text helpers for the island, the control center and the media cards.

function pad(value) { return (value < 10 ? "0" : "") + value; }

function hms(total, withHours) {
    var h = Math.floor(total / 3600), m = Math.floor(total % 3600 / 60), s = total % 60;
    return (h > 0 || withHours ? h + ":" : "") + pad(m) + ":" + pad(s);
}

function wholeSeconds(seconds) {
    return typeof seconds === "number" && isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0;
}

function knownLength(seconds) {
    return typeof seconds === "number" && isFinite(seconds) && seconds > 0;
}

// A countdown never shows 0:00 while time remains, so it rounds up.
function countdown(seconds) {
    return hms(typeof seconds === "number" && isFinite(seconds) ? Math.max(0, Math.ceil(seconds)) : 0);
}

// Elapsed media time shows a second only once it has passed, so it rounds down.
// Beside a track of an hour or more, the position keeps the hour field too
// ("0:05:00 / 1:02:05"), so both labels have the same shape.
function elapsed(seconds, length) {
    return hms(wholeSeconds(seconds), knownLength(length) && Math.floor(length) >= 3600);
}

// A track length, or a placeholder when the player does not know it (a live
// stream or a source that has not reported a length yet).
function mediaLength(seconds) {
    return knownLength(seconds) ? hms(wholeSeconds(seconds)) : "--:--";
}

// Remaining media time is a countdown in the media timeline, not a
// prediction of real-world finishing time (playback rate can vary).
function mediaRemainingSeconds(position, length) {
    if (!knownLength(length) || typeof position !== "number" || !isFinite(position)) return null;
    return Math.ceil(Math.max(0, length - Math.max(0, position)));
}
function mediaRemaining(position, length) {
    const seconds = mediaRemainingSeconds(position, length);
    return seconds === null ? "" : hms(seconds, Math.floor(length) >= 3600);
}
function spokenRemaining(position, length) {
    const seconds = mediaRemainingSeconds(position, length);
    return seconds === null ? "" : spokenElapsed(seconds) + " 남음";
}

// Media time read aloud: "1시간 2분 5초", "3분", "0초".
function spokenElapsed(seconds) {
    var total = wholeSeconds(seconds), parts = [];
    var h = Math.floor(total / 3600), m = Math.floor(total % 3600 / 60), s = total % 60;
    if (h > 0) parts.push(h + "시간");
    if (m > 0) parts.push(m + "분");
    if (s > 0 || parts.length === 0) parts.push(s + "초");
    return parts.join(" ");
}

// The spoken value of a seek bar: "1분 20초 / 3분 5초".
function spokenPosition(position, length) {
    return spokenElapsed(position) + " / " + (knownLength(length) ? spokenElapsed(length) : "길이 알 수 없음");
}

// The media seek step in seconds, from the setting (5 to 60, default 10).
function seekStep(theme) {
    var value = theme ? theme.mediaSeekStep : undefined;
    return typeof value === "number" && isFinite(value) ? Math.max(5, Math.min(60, Math.round(value))) : 10;
}

// Capacity is received in decimal bytes. A missing or unsafe observation
// must never look like an empty disk or a full one.
function storageSpace(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)
            || !Number.isSafeInteger(value.total) || !Number.isSafeInteger(value.available)
            || value.total <= 0 || value.available < 0 || value.available > value.total) return null;
    return {total: value.total, available: value.available};
}

// Available space excludes reserved blocks. Do not call its complement
// "used": the provider does not distinguish used from reserved space.
function storageOverview(value) {
    const space = storageSpace(value);
    if (!space) return null;
    const fraction = space.available / space.total;
    const percent = fraction * 100;
    return {availableFraction: fraction, availablePercent: space.available === 0 ? "0"
        : space.available === space.total ? "100"
        : percent < 0.1 ? "<0.1" : percent > 99.9 ? ">99.9" : percent.toFixed(1),
        warning: space.available < 1000000000 ? "absolute" : fraction <= 0.05 ? "relative" : ""};
}

function storageBytes(value) {
    if (!Number.isSafeInteger(value) || value < 0) return "";
    const units = ["B", "KB", "MB", "GB", "TB", "PB"];
    let scaled = value, index = 0;
    // Compare the one-decimal value that is shown, so 999.95 KB reads 1.0 MB.
    while ((index === 0 ? scaled : Math.round(scaled * 10) / 10) >= 1000
            && index < units.length - 1) {
        scaled /= 1000;
        index++;
    }
    return (index === 0 ? String(scaled) : scaled.toFixed(1)) + " " + units[index];
}

// The breakdown is an estimate, not a filesystem capacity. Reject the whole
// reply if a row could be misleading or the bounded protocol is violated.
function storageBreakdown(value) {
    if (!value || !Array.isArray(value.rows) || value.rows.length > 8
            || typeof value.partial !== "boolean" || !Number.isInteger(value.scanned)
            || value.scanned < 0 || value.scanned > 20000) return null;
    const seen = new Set(), rows = [];
    let previous = Number.MAX_SAFE_INTEGER;
    for (const row of value.rows) {
        if (!row || !["folder","files"].includes(row.kind) || typeof row.name !== "string"
                || !Number.isSafeInteger(row.bytes) || row.bytes <= 0 || row.bytes > previous) return null;
        if (row.kind === "files" ? row.name !== "" : (!row.name || row.name.length > 255
                || row.name === "." || row.name === ".." || /[\/\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(row.name))) return null;
        const key = row.kind + ":" + row.name;
        if (seen.has(key)) return null;
        seen.add(key);
        previous = row.bytes;
        const checked = {kind:row.kind,name:row.name,bytes:row.bytes};
        if (row.openToken !== undefined) {
            if (typeof row.openToken !== "string" || !/^[0-9a-f]{64}$/.test(row.openToken)) return null;
            checked.openToken = row.openToken;
        }
        rows.push(checked);
    }
    return {rows:rows,partial:value.partial,scanned:value.scanned};
}

// The button must still refer to the same visible observation, not just
// a delegate index or a folder name after a refresh.
function storageOpenTarget(snapshot, candidate) {
    if (!snapshot || !candidate || typeof candidate.openToken !== "string"
            || !/^[0-9a-f]{64}$/.test(candidate.openToken)) return null;
    return snapshot.rows.find(row => row.kind === candidate.kind && row.name === candidate.name
        && row.openToken === candidate.openToken) || null;
}

// A timer duration is an integer count of seconds, shared by input and state.
function validTimerSeconds(seconds) {
    return Number.isInteger(seconds) && seconds >= 1 && seconds <= 180 * 60;
}

function timerPart(value, digits) {
    if (typeof value !== "string") return null;
    const normalized = value.trim().replace(/[０-９]/g, char => String(char.charCodeAt(0) - 0xff10));
    if (!normalized) return 0;
    if (!/^[0-9]+$/.test(normalized) || normalized.length > digits) return null;
    return Number(normalized);
}

function timerDuration(minutes, seconds) {
    const m = timerPart(minutes, 3), s = timerPart(seconds, 2);
    if (m === null || s === null || m > 180 || s > 59) return null;
    const total = m * 60 + s;
    return validTimerSeconds(total) ? total : null;
}

// Delayed screenshots share the same integer validation at input and launch.
function validCaptureDelay(seconds) {
    return Number.isInteger(seconds) && seconds >= 0 && seconds <= 60;
}

function captureDelay(value) {
    // An empty edit must not silently become an immediate screenshot.
    if (typeof value !== "string" || !value.trim()) return null;
    const seconds = timerPart(value, 2);
    return validCaptureDelay(seconds) ? seconds : null;
}
