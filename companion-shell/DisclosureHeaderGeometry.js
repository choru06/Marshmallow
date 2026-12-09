// SPDX-License-Identifier: MIT
.pragma library

function finite(value) { return Number.isFinite(value) ? Math.max(0,value) : 0; }

function naturalWidth(padding,title,summary,icon,chevron,gap) {
    const parts = [title,summary,icon,chevron].map(finite).filter(value => value > 0);
    return 2*finite(padding) + parts.reduce((sum,width)=>sum+width,0)
        + Math.max(0,parts.length-1)*finite(gap);
}

function stack(width,padding,title,summary,icon,chevron,gap) {
    // Reserve the chevron and status text rather than letting an unbounded
    // summary force the action title out of its own hit area.
    return finite(width) < naturalWidth(padding,title,summary,icon,chevron,gap);
}
