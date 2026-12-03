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

// Notification markup reduced to plain text. GLib's g_markup_escape_text and
// many apps send numeric references such as &#39; next to the named ones.
function cleanText(text) {
    const named = {lt: "<", gt: ">", quot: "\"", apos: "'", amp: "&", nbsp: " "};
    return String(text || "").replace(/<br\s*\/?>/gi, "\n").replace(/<[^>]*>/g, "")
        .replace(/&(?:#(\d{1,7})|#[xX]([0-9a-fA-F]{1,6})|([a-zA-Z]+));/g, (whole, decimal, hex, name) => {
            if (name !== undefined)
                return Object.prototype.hasOwnProperty.call(named, name) ? named[name] : whole;
            const code = decimal !== undefined ? parseInt(decimal, 10) : parseInt(hex, 16);
            // Control characters, surrogates and out-of-range values stay as written.
            if (!(code >= 0x20 && code <= 0x10ffff) || (code >= 0xd800 && code <= 0xdfff)
                || (code >= 0x7f && code < 0xa0)) return whole;
            return String.fromCodePoint(code);
        });
}

// Steps that turn the rows of a keyed list model into `next`, keeping every
// row whose key stays so views keep its delegate, scroll position and timers.
function keyedPatch(current, next) {
    const rows = Array.from(current);
    const wanted = [];
    for (const key of next) if (!wanted.includes(key)) wanted.push(key);
    const steps = [];
    for (let index = rows.length - 1; index >= 0; --index) {
        if (!wanted.includes(rows[index])) {
            steps.push({op: "remove", index: index});
            rows.splice(index, 1);
        }
    }
    for (let index = 0; index < wanted.length; ++index) {
        if (rows[index] === wanted[index]) continue;
        const from = rows.indexOf(wanted[index]);
        if (from > index) {
            steps.push({op: "move", from: from, to: index});
            rows.splice(index, 0, rows.splice(from, 1)[0]);
        } else {
            steps.push({op: "insert", index: index, key: wanted[index]});
            rows.splice(index, 0, wanted[index]);
        }
    }
    return steps;
}

// Applies keyedPatch to a ListModel whose rows carry `role` as their key.
function syncKeyed(model, role, keys) {
    const current = [];
    for (let index = 0; index < model.count; ++index) current.push(model.get(index)[role]);
    for (const step of keyedPatch(current, keys)) {
        if (step.op === "remove") model.remove(step.index, 1);
        else if (step.op === "move") model.move(step.from, step.to, 1);
        else {
            const row = {};
            row[role] = step.key;
            model.insert(step.index, row);
        }
    }
}

function noteKey(note) {
    return note && note.id !== undefined && note.id !== null ? String(note.id) : "";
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
