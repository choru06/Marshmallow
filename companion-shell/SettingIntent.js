// SPDX-License-Identifier: MIT
.pragma library

// Match words across the separators used by the timezone database.
function matchingZones(zones, query) {
    const tokens = String(query || "").toLowerCase().split(/[\s/_-]+/).filter(Boolean);
    return zones.filter(zone => tokens.every(token => zone.toLowerCase().includes(token)));
}
// Only primitive values are retained, never a live QML object or old snapshot.
function intent(generation, kind, target, current, allowed) {
    return allowed === true ? JSON.stringify([generation,kind,target,current]) : "";
}
function accepts(held, current, invalidated) {
    return !!current && !invalidated && (held === "" || held === current);
}

// Keep the displayed identity, labels and actual command in the intent.
// Equivalent row projections can be rebuilt without invalidating a press.
function navigationIntent(generation, row, command, allowed) {
    if (allowed !== true || !row || !command || typeof row.kind !== "string"
            || typeof row.key !== "string" || !Number.isSafeInteger(generation)) return "";
    return JSON.stringify([generation,row.kind,row.key,row.title,row.detail,row.workspace,
        row.count,row.hidden,command]);
}
