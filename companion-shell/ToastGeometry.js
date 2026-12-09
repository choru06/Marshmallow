// SPDX-License-Identifier: MIT
.pragma library
// Preserve a surviving visible card's offset only when the reader has
// deliberately left the top. At the top new notifications stay prominent.
function anchor(rows, liveKeys, position, height, origin, moving) {
    if (moving || position<=origin+0.5 || height<=0) return null;
    for (const row of rows) {
        if (liveKeys.has(row.key) && row.height>0 && row.y+row.height>position
            && row.y<position+height)
            return {key:row.key,offset:row.y-position};
    }
    return null;
}
function bounded(position,origin,contentHeight,height) {
    return Math.max(origin,Math.min(origin+Math.max(0,contentHeight-height),position));
}
function anchoredPosition(anchor, rows, position, origin, contentHeight,height) {
    const row=anchor ? rows.find(r=>r.key===anchor.key) : null;
    return bounded(row ? row.y-anchor.offset : position,origin,contentHeight,height);
}

// Keep decorative shadow space subordinate to the readable card and output.
// Preserve the established 22px margin on normal screens.
function shadowPadding(width,height) {
    const w=Number.isFinite(width)?Math.max(1,width):1;
    const h=Number.isFinite(height)?Math.max(1,height):1;
    return Math.max(0,Math.min(22,Math.floor((w-276)/2),Math.floor((h-96)/2)));
}
