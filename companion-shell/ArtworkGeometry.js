// SPDX-License-Identifier: MIT
.pragma library

// A rectangular cover fits inside a rounded tile when every corner is
// at least r * (1 - 1/sqrt(2)) from the tile edges. Reserve the remaining
// inset for the arrival translation, without a mask or offscreen layer.
function frame(width, height, radius) {
    if (![width,height,radius].every(Number.isFinite) || width <= 0 || height <= 0)
        return {inset:0, shift:0};
    const short = Math.min(width,height);
    const r = Math.max(0,Math.min(radius,short/2));
    const corner = r * (1 - Math.SQRT1_2);
    const inset = Math.max(corner, Math.min(6,short/3));
    return {inset, shift:Math.max(0,inset-corner)};
}
function scale(value) {
    return Number.isFinite(value) ? Math.max(0.96,Math.min(1,value)) : 1;
}
function shift(value,budget) {
    return Number.isFinite(value) && Number.isFinite(budget)
        ? Math.max(0,Math.min(Math.max(0,budget),value)) : 0;
}
function presentation(active,visible,width,height) {
    return active === true && visible === true && Number.isFinite(width)
        && Number.isFinite(height) && width > 0 && height > 0;
}

// Reserve the maximum media artwork slot before the image request resolves.
// Loading, failure and disabled artwork cannot move the surrounding labels.
function compactSlot(kind, height) {
    const room = Number.isFinite(height) ? Math.max(0, height - 8) : 0;
    return Math.min(kind === "media" ? 24 : 18, room);
}
