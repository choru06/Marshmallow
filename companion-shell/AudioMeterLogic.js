// SPDX-License-Identifier: MIT
.pragma library

function signalGeometry(width, peak, maximum, mirrored) {
    const w = Number.isFinite(width) ? Math.max(0,width) : 0;
    const unit = value => Number.isFinite(value) ? Math.max(0,Math.min(100,value))/100 : 0;
    const p = unit(peak), max = Math.max(p,unit(maximum));
    const markerWidth = Math.min(3,w);
    const x = value => Math.max(0,Math.min(w-markerWidth,w*(mirrored?1-value:value)-markerWidth/2));
    return {fillWidth:w*p, fillX:mirrored?w*(1-p):0, markerX:x(max),
        thresholdX:x(0.95), markerWidth:markerWidth, markerVisible:w>=12 && max>0 && max>p};
}
function sameToggle(a,b) {
    return !!a && !!b && a.run===b.run && a.source===b.source && a.serial===b.serial
        && a.accepting===b.accepting && a.busy===b.busy && a.eligible===b.eligible;
}
