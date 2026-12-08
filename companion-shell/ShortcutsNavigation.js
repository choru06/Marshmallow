.pragma library
// SPDX-License-Identifier: MIT

// Arrow, Home and End keys between pinned-app cells of the shortcuts widget.
// `index` and the result are positions in the whole pinned list; a page shows
// `pageSize` of them in a grid of `columns`. Moving past a page edge lands on
// the neighbouring page, so the keyboard reaches every pin without the pager.
// Returns -1 when the key does not move (first or last pin, unknown key).
function target(move, index, count, pageSize, columns, mirrored) {
    if (![index, count, pageSize].every(Number.isSafeInteger) || count <= 0 || pageSize <= 0 || index < 0 || index >= count) return -1;
    // The model order is logical; horizontal keys follow physical direction.
    if (mirrored === true) {
        if (move === "left") move = "right";
        else if (move === "right") move = "left";
    }
    const cols = Math.max(1, Math.min(Number.isFinite(columns) ? Math.floor(columns) || 1 : 1, pageSize));
    const page = Math.floor(index / pageSize);
    const start = page * pageSize;
    const length = Math.min(pageSize, count - start);
    const local = index - start;
    const column = local % cols;
    let next = -1;
    if (move === "home") next = 0;
    else if (move === "end") next = count - 1;
    else if (move === "left") next = index - 1;
    else if (move === "right") next = index + 1;
    else if (move === "down") {
        if (Math.floor(local / cols) < Math.floor((length - 1) / cols))
            next = start + Math.min(local + cols, length - 1);
        else if (start + pageSize < count)
            next = start + pageSize + Math.min(column, count - start - pageSize - 1);
    } else if (move === "up") {
        if (local >= cols) next = index - cols;
        else if (page > 0) {
            // Only the last page is short, so the previous page is full.
            let slot = Math.floor((pageSize - 1) / cols) * cols + column;
            if (slot > pageSize - 1) slot -= cols;
            next = start - pageSize + slot;
        }
    }
    return next >= 0 && next < count && next !== index ? next : -1;
}
