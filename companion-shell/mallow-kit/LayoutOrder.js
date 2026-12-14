// SPDX-License-Identifier: MIT
.pragma library

// A one-dimensional editor stores stable block IDs, not QML objects, geometry
// or task data. Unknown/retired IDs disappear and new defaults are appended.
function resolve(defaultIds, savedIds) {
    const known = new Set((Array.isArray(defaultIds) ? defaultIds : [])
        .filter(id => typeof id === "string" && id !== ""));
    const remaining = new Set(known);
    const result = [];
    for (const id of (Array.isArray(savedIds) ? savedIds : [])) {
        if (remaining.delete(id))
            result.push(id);
    }
    return result.concat(Array.from(remaining));
}

// Drop beside a stable anchor, never a pixel-derived list index. A vanished
// anchor, self-drop, or preview with no target cannot change saved order.
function place(order, id, anchor, after) {
    const result = Array.isArray(order) ? order.slice() : [];
    const from = result.indexOf(id);
    if (from < 0 || id === anchor || !result.includes(anchor) || typeof after !== "boolean")
        return result;
    result.splice(from, 1);
    result.splice(result.indexOf(anchor) + (after ? 1 : 0), 0, id);
    return result;
}

// Resolve a pointer to one edge of a measured row. The viewport owns its
// clip and rejects pointers outside it before asking. Rows may have different
// heights; gaps use the nearest edge. An empty ID marks a non-target row,
// and space outside the measured list never commits a move.
function targetAt(rows, y, sourceId) {
    if (!Array.isArray(rows) || !Number.isFinite(y)) return null;
    let nearest = null;
    let distance = Infinity;
    let firstTop = Infinity;
    let lastBottom = -Infinity;
    for (const row of rows) {
        if (!row || typeof row.id !== "string"
                || !Number.isFinite(row.top) || !Number.isFinite(row.height) || row.height <= 0)
            continue;
        const bottom = row.top + row.height;
        firstTop = Math.min(firstTop, row.top);
        lastBottom = Math.max(lastBottom, bottom);
        if (y >= row.top && y <= bottom) {
            if (!row.id || row.id === sourceId) return null;
            const after = y >= row.top + row.height / 2;
            return { anchor: row.id, after, edge: after ? bottom : row.top };
        }
        const after = y > bottom;
        const edge = after ? bottom : row.top;
        const gap = Math.abs(y - edge);
        if (gap < distance) {
            distance = gap;
            nearest = { anchor: row.id, after, edge };
        }
    }
    if (y < firstTop || y > lastBottom || !nearest?.anchor || nearest.anchor === sourceId) return null;
    return nearest;
}
