// SPDX-License-Identifier: MIT
.pragma library
function pose(index, count, width, stretch, mirrored) {
    const slot = Math.max(0, width) / Math.max(1, count);
    const size = Math.max(0, slot-8);
    const logical = Math.max(0, Math.min(Math.max(0,count-1), Number.isFinite(index)?index:0));
    const physical = mirrored ? Math.max(0,count-1)-logical : logical;
    const x = physical*slot+Math.min(4,slot/2);
    const f = logical-Math.floor(logical);
    const amount = Math.min(0.12,Math.max(0,Number.isFinite(stretch)?stretch*4:0))*4*f*(1-f);
    const center = x+size/2;
    const limit = size>0 ? 2*Math.min(center,width-center)/size : 1;
    const sx = Math.max(1,Math.min(1+amount,limit));
    return {x:x,scaleX:sx,scaleY:1/sx};
}
function wrap(index,count) {
    return count>0&&Number.isInteger(index)?((index%count)+count)%count:-1;
}
