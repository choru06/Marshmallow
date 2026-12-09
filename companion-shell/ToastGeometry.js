// SPDX-License-Identifier: MIT
.pragma library
// Preserve a surviving visible card's offset only when the reader has
// deliberately left the top. At the top new notifications stay prominent.
function anchorCandidates(rows, position, height, origin, moving) {
    if (moving || position<=origin+0.5 || height<=0) return [];
    const candidates = [];
    for (const row of rows) {
        if (row.height>0 && row.y+row.height>position && row.y<position+height)
            candidates.push({key:row.key,offset:row.y-position});
    }
    return candidates;
}
function survivingAnchor(candidates, liveKeys) {
    return candidates.find(row => liveKeys.has(row.key)) || null;
}
function anchor(rows, liveKeys, position, height, origin, moving) {
    return survivingAnchor(anchorCandidates(rows,position,height,origin,moving),liveKeys);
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

// Reserve readable space below the island before allocating decorative shadow.
// The clearance itself is independent of padding, avoiding a binding cycle.
// Keep at least one physical logical pixel for transient output geometry,
// and give up decorative margins before the nominal 48px interaction span.
function outputEdge(extent,edge,bothSides) {
    const size=Math.max(1,Number.isFinite(extent)?Math.floor(extent):1);
    const requested=Math.max(0,Number.isFinite(edge)?Math.floor(edge):0);
    return Math.min(requested,Math.floor(Math.max(0,size-48)/(bothSides?2:1)));
}
function windowBudget(width,height,islandBottom,edge) {
    const h=Math.max(1,Number.isFinite(height)?Math.floor(height):1);
    const e=outputEdge(h,edge,false);
    const bottom=Math.max(56,Number.isFinite(islandBottom)?Math.ceil(islandBottom):0);
    const pad=shadowPadding(width,Math.max(0,h-e-bottom));
    const top=Math.min(Math.max(56,bottom-pad),Math.max(0,h-48-2*pad-e));
    return {pad:pad,top:top,height:h-top-e,bottomEdge:e};
}

// Top is a deliberate presentation boundary: a stale burst snapshot must
// not pull a reader away from the newest notification after they return.
function carryReadingCandidates(previous, rows, position, height, origin, moving) {
    if (moving || position <= origin + 0.5) return [];
    return previous === null ? anchorCandidates(rows,position,height,origin,false) : previous;
}
