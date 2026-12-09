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
    else if (move === "page-up" || move === "page-down") {
        const destination = start + (move === "page-up" ? -pageSize : pageSize);
        if (destination >= 0 && destination < count)
            next = destination + Math.min(local, count - destination - 1);
    }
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
            // The nearest row is the previous page's last row, even
            // if its trailing cells are empty. Clamp within that row,
            // just as Down clamps into a short row on the next page.
            const rowStart = Math.floor((pageSize - 1) / cols) * cols;
            next = start - pageSize + Math.min(rowStart + column, pageSize - 1);
        }
    }
    return next >= 0 && next < count && next !== index ? next : -1;
}

// A page is an observation of the current model, not an independent cursor.
// Preserve an actual surviving anchor only for external reflow; explicit
// navigation supplies no anchor and follows the requested page instead.
function pageLayout(count, capacity, requested, anchorIndex) {
    const n = Number.isSafeInteger(count) && count >= 0 ? count : 0;
    const cap = Number.isSafeInteger(capacity) && capacity >= 2 ? capacity : 2;
    const size = n > cap ? cap - 1 : cap;
    const pages = Math.max(1, Math.ceil(n / size));
    const anchored = Number.isSafeInteger(anchorIndex) && anchorIndex >= 0 && anchorIndex < n;
    const wanted = anchored ? Math.floor(anchorIndex / size)
        : Number.isSafeInteger(requested) ? requested : 0;
    const page = Math.max(0, Math.min(pages - 1, wanted));
    const start = page * size;
    return {size: size, pages: pages, page: page, start: start, end: start + Math.min(size, n - start)};
}
