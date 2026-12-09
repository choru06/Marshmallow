// SPDX-License-Identifier: MIT
.pragma library
function pose(index, count, width, stretch, mirrored) {
    // Empty or invalid input must not paint a phantom selection, and no
    // non-finite value may be passed to QML transforms.
    if (!Number.isSafeInteger(count) || count <= 0 || !Number.isFinite(width) || width <= 0)
        return {x: 0, scaleX: 1, scaleY: 1};
    const slot = width / count;
    const size = Math.max(0, slot-8);
    const logical = Math.max(0, Math.min(count-1, Number.isFinite(index)?index:0));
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
    if (!Number.isSafeInteger(count) || count <= 0 || !Number.isSafeInteger(index)) return -1;
    const remainder = index % count;
    return remainder < 0 ? remainder + count : remainder || 0;
}

// Limit the translation after stretching, using the actual remaining space.
// The destination gains contact influence only during the final slot.
function pullPose(pose, width, height, pillWidth, pillHeight, distance, dx, dy) {
    if (!pose || ![pose.x, pose.scaleX, pose.scaleY, width, height, pillWidth,
        pillHeight, distance, dx, dy].every(Number.isFinite)
        || width <= 0 || height <= 0 || pillWidth <= 0 || pillHeight <= 0
        || pose.scaleX <= 0 || pose.scaleY <= 0)
        return {x: 0, y: 0};
    const weight = Math.max(0, 1 - Math.abs(distance));
    const cx = pose.x + pillWidth / 2, cy = height / 2;
    const rx = pillWidth * pose.scaleX / 2, ry = pillHeight * pose.scaleY / 2;
    return {x: Math.max(-Math.max(0, cx-rx), Math.min(Math.max(0,width-cx-rx), dx*weight)),
        y: Math.max(-Math.max(0, cy-ry), Math.min(Math.max(0,height-cy-ry), dy*weight))};
}
