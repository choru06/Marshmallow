// SPDX-License-Identifier: MIT
.pragma library

// Preserve the first running identity (direct ID or alias) and pinned order.
// Resolve exact desktop IDs before the unambiguous folded/alias catalog.
// A null folded key quarantines every spelling without an exact match.
function resolveEntry(id, entries, exactEntries) {
    if (typeof id !== "string" || !id) return null;
    if (exactEntries && Object.prototype.hasOwnProperty.call(exactEntries,id))
        return exactEntries[id] || null;
    const key=id.toLowerCase();
    return entries && Object.prototype.hasOwnProperty.call(entries,key) ? entries[key] || null : null;
}
function pinIndex(pins,entry,entries,exactEntries) {
    if (!entry) return -1;
    return pins.findIndex(id=>id===entry.id || resolveEntry(id,entries,exactEntries)?.id===entry.id);
}
// Keep the original compositor ID in runningIds for exact dispatch.
function pinnedRows(pinnedIds, runningIds, entries, exactEntries, exactRunning = true) {
    // Legacy task providers fold IDs before publication. They cannot prove
    // which case-distinct desktop entry is running, even for exact spelling.
    const liveExact = exactRunning ? exactEntries : null;
    const firstEntry = new Map();
    for (let i = 0; i < runningIds.length; ++i) {
        const entry = resolveEntry(runningIds[i],entries,liveExact);
        if (entry && !firstEntry.has(entry.id)) firstEntry.set(entry.id, i);
    }
    const rows = [];
    const seen = new Set();
    function add(id, pinned) {
        const entry = resolveEntry(id,entries,pinned ? exactEntries : liveExact);
        if (!entry || seen.has(entry.id)) return;
        // A null catalogue key represents an ambiguous identity. Never
        // bypass that decision by matching an entry's folded ID directly.
        const live = firstEntry.has(entry.id) ? runningIds[firstEntry.get(entry.id)] : "";
        if (pinned || live) {
            seen.add(entry.id);
            rows.push({entry: entry, pinned: pinned, running: live || ""});
        }
    }
    for (const id of pinnedIds || []) add(id, true);
    for (const id of runningIds) add(id, false);
    return rows;
}
