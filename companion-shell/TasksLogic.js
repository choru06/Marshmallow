.pragma library
.import "LauncherLogic.js" as Launcher

// Pure helpers for TasksWidget: the completion summary, the empty-list copy
// and the keyboard commands of a task row. No QML objects are read here.

// Qt::Key values (qnamespace.h), so the mapping can be tested without Qt.
var keys = {
    returnKey: 0x01000004, enter: 0x01000005, deleteKey: 0x01000007,
    home: 0x01000010, end: 0x01000011, up: 0x01000013, down: 0x01000015,
    f2: 0x01000031
};
// Qt::KeypadModifier: keypad arrows and Enter mean the same as the main keys.
var keypadModifier = 0x20000000;

function progress(items) {
    var list = Array.isArray(items) ? items : [];
    var done = 0;
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].done === true) done += 1;
    var total = list.length;
    return {done: done, total: total, remaining: total - done, ratio: total > 0 ? done / total : 0};
}

// "3/7 완료", plus what is left while anything is.
function progressLabel(summary) {
    if (!summary || summary.total <= 0) return "";
    var text = summary.done + "/" + summary.total + " 완료";
    return summary.remaining > 0 ? text + " · 남은 " + summary.remaining + "개" : text;
}

// What an empty list says, and what to do next.
function emptyMessage(total, visibleCount) {
    if (visibleCount > 0) return "";
    if (!(total > 0)) return "할 일이 없습니다. 위 입력란에 적고 추가를 누르세요.";
    return "남은 할 일이 없습니다. 완료한 할 일은 ‘전체’에서 볼 수 있습니다.";
}

// Space is left to the button itself (it toggles completion).
function rowKeyAction(key, modifiers) {
    var mods = (modifiers | 0) & ~keypadModifier;
    if (mods !== 0) return "";
    switch (key) {
    case keys.f2:
    case keys.returnKey:
    case keys.enter: return "edit";
    case keys.deleteKey: return "remove";
    case keys.up: return "previous";
    case keys.down: return "next";
    case keys.home: return "first";
    case keys.end: return "last";
    default: return "";
    }
}

// The row a movement lands on; it stays put at either end. -1 for no move.
function focusIndex(action, index, count) {
    if (!(count > 0) || index < 0 || index >= count) return -1;
    if (action === "previous") return Math.max(0, index - 1);
    if (action === "next") return Math.min(count - 1, index + 1);
    if (action === "first") return 0;
    if (action === "last") return count - 1;
    return -1;
}

// Search is a view of the existing task list. Normalize only the comparison,
// not the stored text; every non-empty term must match, in any order.
function searchTerms(query) {
    return typeof query === "string" ? query.normalize("NFKC").toLocaleLowerCase().trim().split(/\s+/).filter(Boolean) : [];
}
function searchTasks(items, query) {
    const list = Array.isArray(items) ? items : [];
    const terms = searchTerms(query);
    if (!terms.length) return list;
    // Reuse the launcher’s Hangul decomposition. Two or more consonants
    // are required for fuzzy matching; a lone consonant remains literal.
    if (terms.length === 1) {
        const term = terms[0];
        const fuzzy = term.length >= 2 && Launcher.isInitialsQuery(term);
        return list.filter(item => {
            if (!item || typeof item.text !== "string") return false;
            const text = item.text.normalize("NFKC").toLocaleLowerCase();
            return text.includes(term) || (fuzzy && Launcher.initials(text).includes(term));
        });
    }
    const literal = [], fuzzy = [];
    for (const term of terms)
        (term.length >= 2 && Launcher.isInitialsQuery(term) ? fuzzy : literal).push(term);
    return list.filter(item => {
        if (!item || typeof item.text !== "string") return false;
        const text = item.text.normalize("NFKC").toLocaleLowerCase();
        // All terms are required, so reject literal misses before doing any
        // Hangul decomposition, even if the literal term was typed last.
        if (!literal.every(term => text.includes(term))) return false;
        let leading;
        for (const term of fuzzy) {
            if (text.includes(term)) continue;
            if (leading === undefined) leading = Launcher.initials(text);
            if (!leading.includes(term)) return false;
        }
        return true;
    });
}

// The view owns only its current immutable list while search is open.
// A one-off query uses the original direct path; a repeated query on the
// same snapshot amortizes an index. Empty queries perform no indexing.
function buildTaskSearchIndex(items) {
    return {items: Array.isArray(items) ? items : [], records: null, queried: false, last: null};
}

function searchClassRefines(before, after) {
    if (before.length && !after.length) return false;
    for (const old of before) {
        let found = false;
        for (const term of after) if (term.includes(old)) { found = true; break; }
        if (!found) return false;
    }
    return true;
}

function searchIndexedTasks(index, query) {
    if (!index) return [];
    if (!index.queried) {
        const result = searchTasks(index.items, query);
        if (result !== index.items) index.queried = true;
        return result;
    }
    const terms = searchTerms(query);
    if (!terms.length) return index.items;
    if (!index.records) {
        index.records = [];
        for (const item of index.items)
            if (item && typeof item.text === "string")
                index.records.push({item: item, text: item.text.normalize("NFKC").toLocaleLowerCase()});
    }
    const literal = [], fuzzy = [];
    for (const term of terms)
        (term.length >= 2 && Launcher.isInitialsQuery(term) ? fuzzy : literal).push(term);
    // A term of the same matching class can imply a previous term.
    // A lone literal consonant can become fuzzy on the next keystroke;
    // narrowing from it would drop valid Hangul matches.
    const prior = index.last;
    // Repeating the normalized terms needs no record scan. Return a new
    // array, since a caller can mutate the previously returned view.
    if (prior && literal.length === prior.literal.length && fuzzy.length === prior.fuzzy.length
            && literal.every((term, i) => term === prior.literal[i])
            && fuzzy.every((term, i) => term === prior.fuzzy[i]))
        return prior.matches.map(record => record.item);
    // A broad previous result cannot save enough work to justify refinement.
    const candidates = prior && prior.matches.length * 2 <= index.records.length
        && searchClassRefines(prior.literal, literal) && searchClassRefines(prior.fuzzy, fuzzy)
        ? prior.matches : index.records;
    // Initials are an alternative match: require letters only from literal terms.
    const mask = candidates.length >= 64 ? Launcher.searchLetterMask(literal.join('')) : 0;
    const matchesRecords = [];
    for (const record of candidates) {
        if (mask) {
            if (record.mask === undefined) record.mask = Launcher.searchLetterMask(record.text);
            if ((record.mask & mask) !== mask) continue;
        }
        if (!literal.every(term => record.text.includes(term))) continue;
        let matches = true;
        for (const term of fuzzy) {
            if (record.text.includes(term)) continue;
            if (record.leading === undefined) record.leading = Launcher.initials(record.text);
            if (!record.leading.includes(term)) { matches = false; break; }
        }
        if (matches) matchesRecords.push(record);
    }
    index.last = {literal, fuzzy, matches: matchesRecords};
    return matchesRecords.map(record => record.item);
}

// A row gesture owns the identity and text it displayed. Completion is
// independent of renaming, but part of toggle and deletion intent.
function taskActionTarget(id, text, done) {
    return typeof id === "string" && id && typeof text === "string" && typeof done === "boolean"
        ? {id, text, done} : null;
}

function taskActionItem(items, id, expected, action) {
    if (!Array.isArray(items)) return null;
    let found = null;
    for (const item of items) {
        if (!item || item.id !== id) continue;
        if (found) return null;
        found = item;
    }
    if (!found || !["edit", "toggle", "remove"].includes(action)) return null;
    if (expected === undefined) return found; // non-gesture callers
    if (!expected || expected.id !== id || expected.text !== found.text
            || typeof expected.done !== "boolean"
            || (action !== "edit" && expected.done !== found.done)) return null;
    return found;
}

// The displayed adjacent identity must still match the latest queued list.
// Preserve task objects (including text and completion) and the source list.
function moveTask(items, id, direction, neighborId) {
    if (!Array.isArray(items) || (direction !== -1 && direction !== 1)) return null;
    const at = items.findIndex(item => item.id === id);
    const next = at + direction;
    if (at < 0 || next < 0 || next >= items.length || id === neighborId
            || items[next].id !== neighborId) return null;
    const reordered = items.slice();
    reordered[at] = items[next];
    reordered[next] = items[at];
    return reordered;
}

// Check durable relative order; unrelated additions and edits can coexist.
function moveConfirmed(items, id, direction, neighborId) {
    if (!Array.isArray(items) || (direction !== -1 && direction !== 1) || id === neighborId) return false;
    const at = items.findIndex(item => item.id === id);
    const other = items.findIndex(item => item.id === neighborId);
    return at >= 0 && other >= 0 && (direction === -1 ? at < other : at > other);
}

// A repeated checklist is not a deletion or a new set of tasks. Require the
// exact completed IDs and titles shown at confirmation; leave other records
// alone, including unrelated edits/additions in the latest queued snapshot.
function reopenCompleted(items, snapshot) {
    if (!Array.isArray(items) || !Array.isArray(snapshot) || !snapshot.length) return null;
    const completed = items.filter(item => item.done === true);
    if (completed.length !== snapshot.length || !completed.every((item, i) =>
            snapshot[i] && item.id === snapshot[i].id && item.text === snapshot[i].text)) return null;
    return items.map(item => item.done === true ? Object.assign({}, item, {done:false}) : item);
}

function reopenConfirmed(items, snapshot) {
    return Array.isArray(items) && Array.isArray(snapshot) && snapshot.length > 0
        && snapshot.every(target => target && items.some(item => item.id === target.id && item.done === false));
}

// Undo follows the original next surviving neighbour, then the preceding
// one. If both are gone, use the bounded former index. No existing task
// changes relative order, even when another screen reordered the list.
function restoreIndex(items, record) {
    const next = record.afterId ? items.findIndex(item => item.id === record.afterId) : -1;
    if (next >= 0) return next;
    const previous = record.beforeId ? items.findIndex(item => item.id === record.beforeId) : -1;
    if (previous >= 0) return previous + 1;
    return Math.max(0, Math.min(items.length, Number.isInteger(record.index) ? record.index : items.length));
}
