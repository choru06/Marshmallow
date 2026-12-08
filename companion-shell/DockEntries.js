// SPDX-License-Identifier: MIT
.pragma library

// Preserve the first running identity (direct ID or alias) and pinned order.
// Index the same case-folded catalogue keys used by the launcher. Keep the
// original compositor ID in runningIds for exact dispatch, never send the key.
function pinnedRows(pinnedIds, runningIds, entries) {
    const firstId = new Map();
    const firstEntry = new Map();
    for (let i = 0; i < runningIds.length; ++i) {
        const id = String(runningIds[i]).toLowerCase();
        if (!firstId.has(id)) firstId.set(id, i);
        const entry = entries[id];
        if (entry && !firstEntry.has(entry)) firstEntry.set(entry, i);
    }
    const rows = [];
    const seen = new Set();
    function add(id, pinned) {
        const entry = entries[String(id).toLowerCase()];
        if (!entry || seen.has(entry)) return;
        const own = String(entry.id).toLowerCase();
        const direct = firstId.has(own) ? firstId.get(own) : Infinity;
        const alias = firstEntry.has(entry) ? firstEntry.get(entry) : Infinity;
        const index = Math.min(direct, alias);
        const live = Number.isFinite(index) ? runningIds[index] : "";
        if (pinned || live) {
            seen.add(entry);
            rows.push({entry: entry, pinned: pinned, running: live || ""});
        }
    }
    for (const id of pinnedIds || []) add(id, true);
    for (const id of runningIds) add(id, false);
    return rows;
}
