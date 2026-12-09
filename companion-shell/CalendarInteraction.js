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

// Allocate stable physical slots; never let a previous GridLayout column
// survive a new width decision for one polish cycle. Horizontal and
// vertical plans are separate so wrapped text can measure itself safely.
function actionSlots(available,today,copy,fontSize,gap,mirrored) {
    const w=size(available), g=size(gap), a=Math.max(48,size(today)), b=Math.max(48,size(copy));
    const columns=actionColumns(w,a,b,fontSize,g);
    let rw=w, tx=0, tw=w, cx=0, cw=w;
    if (columns===3) {
        tw=a; cw=b; rw=w-tw-cw-2*g;
        tx=rw+g; cx=tx+tw+g;
    } else if (columns===2) {
        const extra=(w-a-b-g)/2;
        tw=a+extra; cw=w-tw-g; cx=tw+g;
    }
    const x=(left,width)=>mirrored?w-left-width:left;
    return {columns,readingX:x(0,rw),readingWidth:rw,
        todayX:x(tx,tw),todayWidth:tw,copyX:x(cx,cw),copyWidth:cw};
}
function actionRows(columns,reading,today,copy,gap) {
    const r=size(reading), a=size(today), b=size(copy), g=size(gap);
    if (columns===3) {
        const height=Math.max(r,a,b);
        return {height,readingY:(height-r)/2,todayY:(height-a)/2,copyY:(height-b)/2};
    }
    if (columns===2) {
        const line=Math.max(a,b);
        return {height:r+g+line,readingY:0,todayY:r+g+(line-a)/2,copyY:r+g+(line-b)/2};
    }
    return {height:r+g+a+g+b,readingY:0,todayY:r+g,copyY:r+g+a+g};
}
