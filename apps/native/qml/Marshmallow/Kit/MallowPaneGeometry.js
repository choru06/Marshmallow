// SPDX-License-Identifier: MIT
.pragma library

function positive(value, fallback) {
    return Number.isFinite(value) && value >= 0 ? value : fallback;
}
// Keep two non-overlapping panes, with a usable detail region. Compact
// navigation is chosen before either region would fall below its minimum.
function geometry(width, breakpoint, preferredNav, minNav, minDetail, gap, mirrored) {
    const w = positive(width, 0);
    const n = positive(minNav, 200);
    const d = positive(minDetail, 320);
    const g = positive(gap, 12);
    const compact = w < Math.max(positive(breakpoint, 720), n + g + d);
    if (compact) return {compact:true, navX:0, navWidth:w, detailX:0, detailWidth:w};
    const nav = Math.min(w - g - d, Math.max(n, positive(preferredNav, 252)));
    const detail = w - g - nav;
    return {compact:false, navX:mirrored ? detail + g : 0, navWidth:nav,
        detailX:mirrored ? 0 : nav + g, detailWidth:detail};
}
