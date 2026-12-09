// SPDX-License-Identifier: MIT
.pragma library

function size(value) { return Number.isFinite(value) ? Math.max(0, value) : 0; }

// Arrow keys follow the physically displayed neighbour, while week/month
// movement remains chronological and independent of layout direction.
function horizontalDelta(direction, mirrored) {
    if (direction !== -1 && direction !== 1) return 0;
    return mirrored ? -direction : direction;
}

// Work in physical content coordinates, including non-zero origins.
function reveal(current, origin, extent, viewport, left, cellWidth) {
    const low = Number.isFinite(origin) ? origin : 0;
    const width = size(viewport);
    const high = low + Math.max(0, size(extent) - width);
    let next = Number.isFinite(current) ? current : low;
    if (width > 0 && Number.isFinite(left) && size(cellWidth) > 0) {
        if (cellWidth > width || left < next) next = left;
        else if (left + cellWidth > next + width) next = left + cellWidth - width;
    }
    return Math.max(low, Math.min(high, next));
}

function actionColumns(available, today, copy, fontSize, gap) {
    const width = size(available);
    const actions = Math.max(48, size(today)) + Math.max(48, size(copy)) + size(gap);
    const reading = Math.max(96, 6 * size(fontSize));
    return width >= actions + reading + size(gap) ? 3 : width >= actions ? 2 : 1;
}
