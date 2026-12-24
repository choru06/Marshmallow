.pragma library

// Use a delivery sequence rather than wall time: replacements can arrive in
// the same millisecond, and adjusting the clock must not reorder history.
function oldestFirst(notes, order) {
    return notes.slice().sort((a, b) => ((order && order[a.id]) || 0) - ((order && order[b.id]) || 0));
}

function historyNewestFirst(notes, order) {
    return oldestFirst(notes.filter(note => !note.transient), order).reverse();
}

function expiredHistory(notes, popups, limit, criticalUrgency, order) {
    // Resident and critical notifications, and anything still visible, keep their lifetime.
    const ordinary = notes.filter(note => !note.transient && !note.resident
        && note.urgency !== criticalUrgency && !popups.includes(note));
    const excess = Math.max(0, ordinary.length - limit);
    return excess > 0 ? oldestFirst(ordinary, order).slice(0, excess) : [];
}

// Capture identity, content and delivery revision, not just the number of
// rows. An ID may be reused, or the same notification object may be updated.
function clearTargets(entries, app, order) {
    return entries.filter(entry => !app || entry.app === app).map(entry => ({
        key: entry.key, app: entry.app, note: entry.note,
        revision: (order && order[entry.key]) || 0,
        summary: entry.note.summary, body: entry.note.body, urgency: entry.note.urgency
    }));
}

function sameClearTarget(a, b) {
    return !!a && !!b && a.key === b.key && a.app === b.app && a.note === b.note
        && a.revision === b.revision && a.summary === b.summary && a.body === b.body && a.urgency === b.urgency;
}

function sameClearTargets(a, b) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    const byKey = new Map();
    for (const target of b) {
        if (!target || typeof target.key !== "string" || !target.key || byKey.has(target.key)) return false;
        byKey.set(target.key, target);
    }
    for (const target of a) {
        if (!target || !sameClearTarget(target, byKey.get(target.key))) return false;
        byKey.delete(target.key);
    }
    return byKey.size === 0;
}

// Press-time consent belongs to the visible delivery and, where applicable,
// the exact action object and label. A replacement can retain the note ID
// and object, or change only its actions without changing its summary.
function deliveryActionTarget(note, revision, action = null) {
    if (!note || !noteKey(note) || !Number.isFinite(revision)) return null;
    if (action !== null && (!Array.from(note.actions || []).includes(action)
            || typeof action.invoke !== "function")) return null;
    return {key: noteKey(note), app: note.appName || "", note, revision,
        summary: note.summary, body: note.body, urgency: note.urgency,
        action, identifier: action ? action.identifier : "", label: action ? action.text : ""};
}

function sameDeliveryActionTarget(expected, current) {
    return sameClearTarget(expected, current) && expected.action === current.action
        && expected.identifier === current.identifier && expected.label === current.label;
}

// App names are display groups supplied by the notification sender, not
// authenticated application identities. Never use a summary as a mute key.
var mutedAppLimit = 32;
function muteKey(value) {
    if (typeof value !== "string") return "";
    // Reject control characters before whitespace folding; otherwise a newline
    // or tab can alias an unrelated display group and mute its notifications.
    if (/[\x00-\x1f\x7f-\x9f]/.test(value)) return "";
    const name = value.replace(/\s+/g, " ").trim();
    return name && name.length <= 128 && !/[\x00-\x1f\x7f-\x9f]/.test(name) ? name : "";
}
function changeMutedApps(apps, app, muted) {
    const key = muteKey(app);
    if (!key || typeof muted !== "boolean") return apps;
    if (muted) return apps.includes(key) || apps.length >= mutedAppLimit ? apps : apps.concat([key]);
    return apps.includes(key) ? apps.filter(value=>value !== key) : apps;
}
// The saved list is republished with every settings snapshot. Compare its
// contents so an unrelated settings write does not re-plan visible popups.
function sameMutedApps(a, b) {
    if (a === b) return true;
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    for (let index = 0; index < a.length; ++index) if (a[index] !== b[index]) return false;
    return true;
}
// A temporary quiet period is session-only, with a small set of explicit
// choices. A clock change beyond the originally selected duration ends it.
var temporaryQuietDurations = [15, 30, 60, 120];
// A held action belongs to the same quiet period and service. Remaining
// minute ticks do not change that identity.
function sameQuietIntent(a, b) {
    return !!a && !!b && a.center === b.center && a.until === b.until
        && a.active === b.active && a.allowed === b.allowed;
}
function temporaryQuietMinutes(until, now, duration = 60) {
    if (!temporaryQuietDurations.includes(duration) || !Number.isSafeInteger(until)
            || !Number.isSafeInteger(now) || until <= 0) return 0;
    const remaining = until - now;
    return remaining > 0 && remaining <= duration * 60000 ? Math.ceil(remaining / 60000) : 0;
}

// History retention. The shell keeps notifications in memory only, so
// "session" (0) is the default and the longer choices only age entries out
// of a long-running session. Minutes since the last presentation.
var retentionChoices = [0, 60, 1440, 10080];
function retentionMinutes(value) {
    return retentionChoices.includes(value) ? value : 0;
}
// Resident and critical notifications, and anything still on screen as a
// popup, keep their lifetime, as with the history size limit. A note that has
// not been presented yet (no arrival time) or whose time lies in the future
// (a clock moved backwards) is never treated as expired.
function retentionEligible(note, arrived, popups, criticalUrgency) {
    return !!note && !note.transient && !note.resident && note.urgency !== criticalUrgency
        && !(Array.isArray(popups) && popups.includes(note))
        && !!arrived && Object.prototype.hasOwnProperty.call(arrived, note.id)
        && Number.isFinite(arrived[note.id]) && arrived[note.id] > 0;
}
function retentionExpired(notes, arrived, popups, minutes, criticalUrgency, now) {
    const kept = retentionMinutes(minutes);
    if (!kept || !Number.isFinite(now)) return [];
    const limit = kept * 60000;
    return Array.from(notes || []).filter(note => retentionEligible(note, arrived, popups, criticalUrgency)
        && arrived[note.id] <= now && now - arrived[note.id] >= limit);
}
// Milliseconds until the next entry could age out, or -1 when none can.
function nextRetentionDelay(notes, arrived, popups, minutes, criticalUrgency, now) {
    const kept = retentionMinutes(minutes);
    if (!kept || !Number.isFinite(now)) return -1;
    const limit = kept * 60000;
    let next = -1;
    for (const note of Array.from(notes || [])) {
        if (!retentionEligible(note, arrived, popups, criticalUrgency)) continue;
        const delay = Math.max(0, arrived[note.id] + limit - now);
        if (next < 0 || delay < next) next = delay;
    }
    return next;
}
// A single light timer: wake at the next deadline, but at least a minute
// apart and at most an hour, so a suspended or skewed clock is re-checked.
function retentionCheckInterval(delay) {
    if (!Number.isFinite(delay) || delay < 0) return -1;
    return Math.max(60000, Math.min(3600000, Math.ceil(delay)));
}

// Lock-screen privacy: while the session is locked, a notification shows its
// app name and this generic line only. Never its summary, body, image or
// action labels (a label such as "Reply to Mina" can reveal content too).
var lockedSummary = "새 알림";
function presentedSummary(note, hidden) {
    if (hidden) return lockedSummary;
    return note ? cleanText(note.summary) : "";
}
function presentedBody(note, hidden) {
    return hidden || !note ? "" : cleanText(note.body);
}
// Icon candidates in preference order. The sender's image is content; the
// app icon and desktop entry only identify the app already named.
function presentedImageCandidates(note, hidden) {
    if (!note) return [];
    return hidden ? [note.appIcon, note.desktopEntry] : [note.image, note.appIcon, note.desktopEntry];
}
function presentedActionIndexes(note, hidden) {
    if (hidden || !note || !note.actions) return [];
    return Array.from(note.actions).reduce((rows, action, index) => {
        if (action && action.identifier !== "default" && action.text) rows.push(index);
        return rows;
    }, []);
}
function presentedCopyText(note, hidden) {
    return hidden ? "" : copyText(note);
}

function popupAllowed(note, criticalUrgency, quiet, mutedApps) {
    if (note.urgency === criticalUrgency) return true;
    const key = muteKey(note.appName);
    return !quiet && !(key && Array.isArray(mutedApps) && mutedApps.includes(key));
}
function suppressedPopups(popups, criticalUrgency, quiet, mutedApps) {
    const retained=[], transientNotes=[];
    for (const note of popups) {
        if (popupAllowed(note,criticalUrgency,quiet,mutedApps)) retained.push(note);
        else if (note.transient) transientNotes.push(note);
    }
    return {retained:retained,expire:transientNotes};
}
function quietPopups(popups, criticalUrgency) {
    return suppressedPopups(popups,criticalUrgency,true,[]);
}
// Keep critical alerts above ordinary arrivals, preserving the order within
// each urgency group. A rejected or evicted ordinary note remains in history;
// only transient notes, which have no history, need to expire.
function popupPlan(popups, note, limit, criticalUrgency, quiet, mutedApps) {
    const candidates = popups.includes(note) ? popups : [note].concat(popups);
    const critical = candidates.filter(item => item.urgency === criticalUrgency);
    const ordinary = candidates.filter(item => item.urgency !== criticalUrgency
        && popupAllowed(item,criticalUrgency,quiet,mutedApps));
    const retained = critical.concat(ordinary).slice(0, limit);
    return {retained: retained, expire: candidates.filter(item => item.transient && !retained.includes(item))};
}

function retainedTimes(notes, times) {
    const result = Object.create(null);
    for (const note of notes) {
        if (Object.prototype.hasOwnProperty.call(times, note.id)) result[note.id] = times[note.id];
    }
    // The result is a subset of the own keys of these plain revision maps.
    // Preserve identity when pruning has nothing to remove.
    return Object.keys(result).length === Object.keys(times).length ? times : result;
}

// Strip tag-like markup, not ordinary comparisons ("< 10", "<3").
// A quoted '>' cannot end a tag. Scan each character at most once;
// an incomplete candidate stays literal, as does a bare '<'.
function stripTags(text) {
    const end = text.lastIndexOf(">");
    if (end < 0) return text;
    const parts = [];
    let kept = 0, at = 0;
    while ((at = text.indexOf("<", at)) >= 0 && at < end) {
        if (!/[A-Za-z_:/!?]/.test(text.charAt(at + 1))) {
            ++at;
            continue;
        }
        let quote = "", close = at + 1;
        for (; close <= end; ++close) {
            const c = text[close];
            if (quote) {
                if (c === quote) quote = "";
            } else if (c === '"' || c === "'") quote = c;
            else if (c === ">") break;
        }
        if (close > end) break;
        parts.push(text.slice(kept, at));
        kept = at = close + 1;
    }
    if (!kept) return text;
    parts.push(text.slice(kept));
    return parts.join("");
}

// Notification markup reduced to plain text. GLib's g_markup_escape_text and
// many apps send numeric references such as &#39; next to the named ones.
function cleanText(text) {
    let plain = String(text || "");
    const firstTag = plain.indexOf("<");
    // Plain notifications (and unmatched angle brackets) need no markup pass.
    if (firstTag >= 0 && plain.lastIndexOf(">") > firstTag) {
        const withBreaks = plain.replace(/<br\s*\/?>/gi, "\n");
        plain = stripTags(withBreaks);
    }
    if (!plain.includes("&")) return plain;
    const named = {lt: "<", gt: ">", quot: "\"", apos: "'", amp: "&", nbsp: " "};
    return plain.replace(/&(?:#(\d{1,7})|#[xX]([0-9a-fA-F]{1,6})|([a-zA-Z]+));/g, (whole, decimal, hex, name) => {
            if (name !== undefined)
                return Object.prototype.hasOwnProperty.call(named, name) ? named[name] : whole;
            const code = decimal !== undefined ? parseInt(decimal, 10) : parseInt(hex, 16);
            // Control characters, surrogates and out-of-range values stay as written.
            if (!(code >= 0x20 && code <= 0x10ffff) || (code >= 0xd800 && code <= 0xdfff)
                || (code >= 0x7f && code < 0xa0)) return whole;
            return String.fromCodePoint(code);
        });
}

// Copy the same plain text the card displays, including the full body
// rather than its visually elided lines. Never copy markup or action URLs.
function copyText(note) {
    if (!note) return "";
    return [cleanText(note.summary), cleanText(note.body)].filter(text => text.trim().length > 0).join("\n");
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

// Search only the human-readable history already held by the shell. Normalize
// the index once per history update, not once per keypress. Never alter a note.
function searchNormalized(value) {
    return String(value || "").normalize("NFKC").toLowerCase();
}

function searchIndex(app, note) {
    return searchNormalized([app, cleanText(note.summary), cleanText(note.body)].join(" "));
}

function searchTerms(query) {
    const normalized = searchNormalized(String(query || "").slice(0, 120)).slice(0, 120).trim();
    return normalized ? normalized.split(/\s+/) : [];
}

function matchesSearch(index, terms) {
    return terms.every(term => index.includes(term));
}

// Read acknowledgements belong to a delivery, not to the reusable D-Bus ID.
function isUnread(note, order, readOrder) {
    if (!note || note.transient) return false;
    const revision = order && order[note.id];
    return Number.isFinite(revision) && revision > 0
        && (!readOrder || readOrder[note.id] !== revision);
}
function unreadCount(notes, order, readOrder) {
    return notes.filter(note => isUnread(note, order, readOrder)).length;
}
// A duplicate delivery key is ambiguous, even if the first object matches.
// Same identity-index pattern as SwitcherLayout.windowIndex. Never retain
// this index across observations or choose a winner based on arrival order.
function deliveryIndex(notes) {
    const byKey = new Map();
    for (const note of notes) {
        const key = noteKey(note);
        if (key) byKey.set(key, byKey.has(key) ? null : note);
    }
    return byKey;
}
function markRead(notes, order, readOrder, targets) {
    if (readOrder == null || !Array.isArray(targets) || !targets.length) return readOrder;
    const byKey = deliveryIndex(notes);
    let next = readOrder;
    for (const target of targets) {
        if (!target) continue;
        const note = byKey.get(target.key);
        if (!isUnread(note, order, next)) continue;
        const current = {key: noteKey(note), app: target.app, note: note,
            revision: order[note.id], summary: note.summary, body: note.body, urgency: note.urgency};
        if (!sameClearTarget(target, current)) continue;
        if (next === readOrder) next = Object.assign(Object.create(null), readOrder);
        next[note.id] = current.revision;
    }
    return next;
}


// Reopening a read delivery is an acknowledgement change only. Do not
// present the notification again or change its arrival revision.
function isRead(note, order, readOrder) {
    if (!note || note.transient || !readOrder) return false;
    const revision = order && order[note.id];
    return Number.isFinite(revision) && revision > 0 && readOrder[note.id] === revision;
}
function markUnread(notes, order, readOrder, targets) {
    if (readOrder == null || !Array.isArray(targets) || !targets.length) return readOrder;
    const byKey = deliveryIndex(notes);
    let next = readOrder;
    for (const target of targets) {
        if (!target) continue;
        const note = byKey.get(target.key);
        if (!isRead(note, order, next)) continue;
        const current = {key: noteKey(note), app: target.app, note: note,
            revision: order[note.id], summary: note.summary, body: note.body, urgency: note.urgency};
        if (!sameClearTarget(target, current)) continue;
        if (next === readOrder) next = Object.assign(Object.create(null), readOrder);
        delete next[note.id];
    }
    return next;
}

// The read filter is a view over existing history, not an acknowledgement.
// Unknown read state must never be presented as unread.
function filterHistory(entries, app, terms, unreadOnly, order, readOrder) {
    return entries.filter(entry => (!app || entry.app === app)
        && matchesSearch(entry.searchText, terms)
        && (!unreadOnly || (readOrder != null && isUnread(entry.note, order, readOrder))));
}

// A search acknowledgement must never broaden to the entire app/history
// when the query is empty. Only current unread delivery snapshots are eligible.
function unreadActionTargets(entries, app, searchOpen, query, order, readOrder) {
    if (readOrder == null) return [];
    const terms = searchOpen ? searchTerms(query) : [];
    if (searchOpen && !terms.length) return [];
    return clearTargets(filterHistory(entries, app, terms, true, order, readOrder), "", order);
}

// Keep the non-search history path free of cache records and body parsing.
function uncachedHistory(notes, searchOpen) {
    const byKey = Object.create(null), apps = Object.create(null), entries = [];
    for (const note of notes) {
        const key = noteKey(note);
        if (!key || byKey[key]) continue;
        const app = (note.appName || "").replace(/\s+/g, " ").trim()
            || cleanText(note.summary).replace(/\s+/g, " ").trim() || "이름 없는 앱";
        byKey[key] = note;
        apps[app] = (apps[app] || 0) + 1;
        entries.push({key: key, app: app, note: note,
            searchText: searchOpen ? searchIndex(app, note) : ""});
    }
    return {byKey, apps, entries};
}

// Per-page search cache: keep only current notification identities and exact
// raw input strings. Read all live text even on hits so QML keeps observing
// in-place edits. Never share private text between outputs or providers.
function createHistoryBuilder() {
    const maxEntries = 128, maxUnits = 512 * 1024;
    let previous = null, previousOwner = null;
    function textValue(value) {
        return typeof value === "string" || value === undefined || value === null;
    }
    return function build(notes, searchOpen, owner, visible) {
        if (!searchOpen || !visible) {
            previous = null;
            previousOwner = null;
            return uncachedHistory(notes, searchOpen);
        }
        const prior = previousOwner === owner ? previous : null;
        const next = new Map();
        previous = next;
        previousOwner = owner;
        let units = 0;
        const byKey = Object.create(null), apps = Object.create(null), entries = [];
        for (const note of notes) {
            const key = noteKey(note);
            if (!key || byKey[key]) continue;
            const rawApp = note.appName || "", summary = note.summary, body = note.body;
            let app, index, record = prior && prior.get(key);
            if (!record || record.note !== note || record.rawApp !== rawApp
                    || record.summary !== summary || record.body !== body) {
                const plainSummary = cleanText(summary);
                app = rawApp.replace(/\s+/g, " ").trim()
                    || plainSummary.replace(/\s+/g, " ").trim() || "이름 없는 앱";
                index = searchNormalized([app, plainSummary, cleanText(body)].join(" "));
                record = typeof rawApp === "string" && textValue(summary) && textValue(body)
                    ? {note, rawApp, summary, body, app, index, units:key.length + rawApp.length
                        + (summary || "").length + (body || "").length + app.length + index.length} : null;
            } else {
                app = record.app;
                index = record.index;
            }
            if (record && next.size < maxEntries && units + record.units <= maxUnits) {
                next.set(key, record);
                units += record.units;
            }
            byKey[key] = note;
            apps[app] = (apps[app] || 0) + 1;
            entries.push({key, app, note, searchText:index});
        }
        return {byKey, apps, entries};
    };
}

