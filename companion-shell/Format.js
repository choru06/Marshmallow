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
