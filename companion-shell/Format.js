.pragma library

// Shared text helpers for the island, the control center and the media cards.

function pad(value) { return (value < 10 ? "0" : "") + value; }

function hms(total) {
    var h = Math.floor(total / 3600), m = Math.floor(total % 3600 / 60), s = total % 60;
    return (h > 0 ? h + ":" : "") + pad(m) + ":" + pad(s);
}

// A countdown never shows 0:00 while time remains, so it rounds up.
function countdown(seconds) {
    return hms(typeof seconds === "number" && isFinite(seconds) ? Math.max(0, Math.ceil(seconds)) : 0);
}

// Elapsed media time shows a second only once it has passed, so it rounds down.
function elapsed(seconds) {
    return hms(typeof seconds === "number" && isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0);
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
        rows.push({kind:row.kind,name:row.name,bytes:row.bytes});
    }
    return {rows:rows,partial:value.partial,scanned:value.scanned};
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
