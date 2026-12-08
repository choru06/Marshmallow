// SPDX-License-Identifier: MIT
.pragma library

// Preserve the first running identity (direct ID or alias) and pinned order.
// Index the same case-folded catalogue keys used by the launcher. Keep the
// original compositor ID in runningIds for exact dispatch, never send the key.
function pinnedRows(pinnedIds, runningIds, entries) {
    const firstEntry = new Map();
    for (let i = 0; i < runningIds.length; ++i) {
        const id = String(runningIds[i]).toLowerCase();
        const entry = entries[id];
        if (entry && !firstEntry.has(entry)) firstEntry.set(entry, i);
    }
    const rows = [];
    const seen = new Set();
    function add(id, pinned) {
        const entry = entries[String(id).toLowerCase()];
        if (!entry || seen.has(entry)) return;
        // A null catalogue key represents an ambiguous identity. Never
        // bypass that decision by matching an entry's folded ID directly.
        const live = firstEntry.has(entry) ? runningIds[firstEntry.get(entry)] : "";
        if (pinned || live) {
            seen.add(entry);
            rows.push({entry: entry, pinned: pinned, running: live || ""});
        }
    }
    for (const id of pinnedIds || []) add(id, true);
    for (const id of runningIds) add(id, false);
    return rows;
}
