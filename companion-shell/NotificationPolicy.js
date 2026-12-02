.pragma library

function expiredHistory(notes, popups, limit, criticalUrgency) {
    // Resident and critical notifications, and anything still visible, keep their lifetime.
    const ordinary = notes.filter(note => !note.transient && !note.resident
        && note.urgency !== criticalUrgency && !popups.includes(note));
    return ordinary.slice(0, Math.max(0, ordinary.length - limit));
}

function retainedTimes(notes, times) {
    const result = Object.create(null);
    for (const note of notes) {
        if (Object.prototype.hasOwnProperty.call(times, note.id)) result[note.id] = times[note.id];
    }
    return result;
}

function popupDuration(milliseconds) {
    // Quickshell 0.3.2 forwards D-Bus expire_timeout unchanged (milliseconds),
    // despite its reference documentation describing this property as seconds.
    // Zero explicitly asks for no automatic expiry; -1 chooses the server default.
    if (milliseconds === 0) return 0;
    if (!Number.isFinite(milliseconds) || milliseconds < 0) return 5000;
    return Math.round(Math.max(2000, Math.min(2147483647, milliseconds)));
}

function isIconName(value) {
    return typeof value === "string" && value.length > 0 && value.length <= 256
        && value !== "." && value !== ".." && !/[\x00-\x1f\x7f/\\:?#]/.test(value);
}

function safeImageSource(value) {
    if (typeof value !== "string" || value.length > 4096 || /[\x00-\x1f\x7f]/.test(value)) return "";
    // These are Quickshell's own local providers, used for D-Bus image data and theme icons.
    if (/^image:\/\/(?:qsimage|qspixmap)\/\d+(?:\/\d+)?$/.test(value)) return value;
    if (value.startsWith("image://icon/")) {
        const name = value.slice(13);
        if (isIconName(name)) return value;
        return name.startsWith("/") || /^file:/i.test(name) ? safeImageSource(name) : "";
    }
    let path = value;
    if (/^file:\/\//i.test(value)) {
        if (/^file:\/\/localhost\//i.test(value)) path = value.slice(16);
        else if (/^file:\/\/\//i.test(value)) path = value.slice(7);
        else return ""; // No remote file authorities or network paths.
        try { path = decodeURIComponent(path); } catch (_) { return ""; }
    } else if (/^file:\//i.test(value)) {
        try { path = decodeURIComponent(value.slice(5)); } catch (_) { return ""; }
    }
    if (!path.startsWith("/") || path.startsWith("//") || /[\x00-\x1f\x7f]/.test(path)) return "";
    try {
        return "file://" + path.split("/").map(encodeURIComponent).join("/");
    } catch (_) {
        return "";
    }
}
