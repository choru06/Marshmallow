// SPDX-License-Identifier: MIT
.pragma library

var historyLimit = 40;
var pinLimit = 10;

function addText(history, value, pinned = []) {
    if (typeof value !== "string" || !value.trim() || value.length > 32768 || value.includes("\u0000"))
        return history;
    // The watcher can report the same current selection again. If it is
    // already first, the recorded history and its confirmation are unchanged.
    if (pinned.includes(value) || history[0] === value) return history;
    return [value].concat(history.filter(item => item !== value)).slice(0, historyLimit - pinned.length);
}

function togglePin(history, value) {
    if (history.pinned.includes(value)) {
        const pinned = history.pinned.filter(item => item !== value);
        return {pinned: pinned, recent: addText(history.recent, value, pinned)};
    }
    if (history.pinned.length >= pinLimit || !history.recent.includes(value)) return history;
    return {
        pinned: history.pinned.concat([value]),
        recent: history.recent.filter(item => item !== value)
    };
}

// Every mutation replaces the history object. Confirm only the exact snapshot.
function clearRecorded(history, expected, keepPinned) {
    if (!history || history !== expected || typeof keepPinned !== "boolean") return history;
    if (keepPinned)
        return history.recent.length ? {pinned: history.pinned, recent: []} : history;
    return history.pinned.length || history.recent.length ? {pinned: [], recent: []} : history;
}

// Search is a projection only: preserve original clipboard text and pin order.
function searchText(value) {
    return value.normalize("NFKC").toLowerCase();
}

function filterHistory(history, query, pinnedOnly, literal = false) {
    const values = pinnedOnly ? history.pinned : history.pinned.concat(history.recent);
    // Literal mode is useful for paths and code: no folding or trimming.
    if (literal === true) return values.filter(value => value.includes(query));
    const words = searchText(query).trim().split(/\s+/).filter(Boolean);
    return values.filter(value => {
        if (!words.length) return true;
        const candidate = searchText(value);
        return words.every(word => candidate.includes(word));
    });
}

// An index is a short-lived projection of one immutable history snapshot.
// Keep the raw value for actions and display; only the normalized text is
// used for matching. The caller owns its lifetime (no module-global cache).
function indexHistory(history, previous = null) {
    // Exact raw values, not folded text, identify the surviving records.
    // This lookup lives only for the rebuild; removed records are not retained.
    const retained = previous ? previous.pinned.concat(previous.recent) : [];
    const index = values => values.map(value => retained.find(entry => entry.value === value)
        || {value: value, text: searchText(value)});
    return {pinned: index(history.pinned), recent: index(history.recent)};
}

// Owned by one visible search card. Passing null releases the last projection;
// no module-global state or older history is kept.
function createHistoryIndexer() {
    let previous = null;
    return history => {
        previous = history ? indexHistory(history, previous) : null;
        return previous;
    };
}

function filterIndexedHistory(index, query, pinnedOnly, literal = false) {
    if (!index) return [];
    const entries = pinnedOnly ? index.pinned : index.pinned.concat(index.recent);
    if (literal === true) return entries.filter(entry => entry.value.includes(query)).map(entry => entry.value);
    const words = searchText(query).trim().split(/\s+/).filter(Boolean);
    return entries.filter(entry => words.every(word => entry.text.includes(word)))
        .map(entry => entry.value);
}

// After deletion, keep the next surviving row (or previous at the end).
function nextAfterRemoval(values, removed) {
    const index = values.indexOf(removed);
    if (index < 0) return "";
    return values[index + 1] || values[index - 1] || "";
}

function validPower(value) {
    const allowed = ["power-saver", "balanced", "performance"];
    return !!value && Array.isArray(value.profiles) && value.profiles.every(p => allowed.includes(p))
        && new Set(value.profiles).size === value.profiles.length
        && (value.profiles.length ? value.profiles.includes(value.active) : value.active === "");
}

function validPalette(value) {
    return !!value && typeof value.accent === "string" && typeof value.tint === "string"
        && /^#[0-9a-f]{6}$/i.test(value.accent) && /^#[0-9a-f]{6}$/i.test(value.tint);
}

function paletteOptions(value) {
    if (!validPalette(value)) return [];
    const primary = {accent: value.accent.toUpperCase(), tint: value.tint.toUpperCase()};
    const result = [primary];
    if (!Array.isArray(value.alternatives) || value.alternatives.length > 3) return result;
    for (const candidate of value.alternatives) {
        if (!validPalette(candidate)) continue;
        const pair = {accent: candidate.accent.toUpperCase(), tint: candidate.tint.toUpperCase()};
        if (!result.some(item => item.accent === pair.accent && item.tint === pair.tint)) result.push(pair);
        if (result.length === 3) break;
    }
    return result;
}

// Never keep a preview for a hidden, deleted or unavailable record. Use the
// exact value, not the normalized search text or the shortened row caption.
function previewTarget(visible, value, ready) {
    return ready === true && typeof value === "string" && Array.isArray(visible)
        && visible.includes(value) ? value : "";
}


// Disclosure is only a projection over the original visible values. An
// invalid queued click must not select a different record.
function toggleActionsTarget(visible, current, requested, ready) {
    const retained = previewTarget(visible, current, ready);
    const next = previewTarget(visible, requested, ready);
    return !next ? retained : retained === next ? "" : next;
}

// Empty current means the search field. Never wrap at the edges.
function adjacentRecord(visible, current, direction) {
    if (!Array.isArray(visible) || (direction !== 1 && direction !== -1)) return "";
    if (current === "") return direction === 1 ? (visible[0] || "") : "";
    const index = visible.indexOf(current);
    return index < 0 ? "" : (visible[index + direction] || "");
}
