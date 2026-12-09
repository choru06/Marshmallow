// SPDX-License-Identifier: MIT
.pragma library

function sameRows(a, b) {
    return a.length === b.length && a.every((row, i) => row.index === b[i].index
        && row.label === b[i].label && row.text === b[i].text);
}

function sameTable(a, b) {
    return a.previous === b.previous && a.following === b.following && sameRows(a.rows, b.rows);
}

function uniqueIndices(rows) {
    return new Set(rows.map(row => row.index)).size === rows.length;
}

function sameIntent(a, b) {
    return !!a && !!b && a.provider === b.provider && a.session === b.session
        && a.revision === b.revision && a.output === b.output
        && a.action === b.action && a.index === b.index && a.allowed && b.allowed;
}

function clamp(value, low, high) { return Math.max(low, Math.min(high, value)); }

function popupGeometry(width, height, originX, originY, rect, desiredHeight) {
    if (!Number.isFinite(width) || !Number.isFinite(height) || width < 1 || height < 1)
        return {x:0,y:0,width:0,height:0,side:"none"};
    const ex = Math.min(8, (width-1)/2), ey = Math.min(8, (height-1)/2);
    const w = Math.min(360, width-2*ex), maxH = height-2*ey;
    let h = Math.min(maxH, Math.max(1, Number.isFinite(desiredHeight) ? desiredHeight : 1));
    const valid = Array.isArray(rect) && rect.length === 4 && rect.every(Number.isFinite)
        && rect[2] >= 0 && rect[3] >= 0 && Number.isFinite(originX) && Number.isFinite(originY);
    const spot = valid && rect.some(value => value !== 0);
    const x = clamp(spot ? rect[0]-originX : 12, ex, width-w-ex);
    if (!spot) return {x,y:clamp(48,ey,height-h-ey),width:w,height:h,side:"fallback"};
    const localY = rect[1]-originY;
    const below = clamp(localY+Math.max(16,rect[3])+6,ey,height-ey);
    const above = clamp(localY-6,ey,height-ey);
    const belowSpace = height-ey-below, aboveSpace = above-ey;
    if (h <= belowSpace) return {x,y:below,width:w,height:h,side:"below"};
    if (h <= aboveSpace) return {x,y:above-h,width:w,height:h,side:"above"};
    // Prefer a scrollable side that can still fit a 48px control plus padding.
    if (Math.max(belowSpace,aboveSpace) >= Math.min(h,68)) {
        if (belowSpace >= aboveSpace) return {x,y:below,width:w,height:belowSpace,side:"below"};
        return {x,y:ey,width:w,height:aboveSpace,side:"above"};
    }
    return {x,y:clamp(below,ey,height-h-ey),width:w,height:h,side:"overlap"};
}

function scrollOffset(current, top, size, viewport, content) {
    if (![current,top,size,viewport,content].every(Number.isFinite) || viewport <= 0 || size <= 0)
        return Number.isFinite(current) ? current : 0;
    const max = Math.max(0,content-viewport);
    let next = clamp(current,0,max);
    if (top < next || size > viewport) next = top;
    else if (top+size > next+viewport) next = top+size-viewport;
    return clamp(next,0,max);
}
