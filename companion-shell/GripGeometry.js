// SPDX-License-Identifier: MIT
.pragma library

// A capsule stretched horizontally redistributes its projected area.
function clamp(value, low, high) {
    return Number.isFinite(value) ? Math.max(low, Math.min(high, value)) : low;
}
function gripPose(progress, stretch) {
    const width = 44 + 20 * clamp(progress, 0, 1) * clamp(stretch / 0.035, 0, 1);
    const corner = 1 - Math.PI / 4;
    const area = 44 * 5 - corner * 25;
    const height = 2 * area / (width + Math.sqrt(width * width - 4 * corner * area));
    return {width: width, height: height};
}
// Choose the half away from the instruction; the grip stays within its
// fixed hit rectangle. Position depends on actual content geometry.
function gripY(height, gripHeight, direction, reveal) {
    const rest = Math.max(0, (height - gripHeight) / 2);
    const inset = Math.min(8, rest);
    const active = direction > 0 ? inset : Math.max(0, height - gripHeight - inset);
    return rest + (active - rest) * clamp(reveal, 0, 1);
}

// Ready is the recognizer's release candidate, not animated progress.
function detentPose(availableWidth, gripWidth, ready) {
    const width = Number.isFinite(gripWidth) ? Math.max(0, gripWidth) + 18 : 0;
    return {visible: ready === true && width > 18
        && Number.isFinite(availableWidth) && availableWidth >= width, width: width};
}

// Keep instruction and painted grip in disjoint bands. Shrink the whole
// capsule only when the physical target is smaller than its normal pose;
// the recognizer and its thresholds do not depend on this paint geometry.
function gripLayout(width,height,pose,direction,reveal,hintHeight,active) {
    const w=Number.isFinite(width)?Math.max(0,width):0;
    const h=Number.isFinite(height)?Math.max(0,height):0;
    const hint=Number.isFinite(hintHeight)?Math.max(0,hintHeight):0;
    const hintVisible=active===true && w>0 && hint>0 && h>=hint+6;
    const reserved=hintVisible?hint+6:0;
    const band=h-reserved;
    const top=direction>0?0:reserved;
    const scale=Math.max(0,Math.min(1,w/pose.width,band/pose.height));
    const gw=pose.width*scale, gh=pose.height*scale;
    const y=top+gripY(band,gh,direction,reveal);
    const center=y+gh/2;
    return {width:gw,height:gh,y:y,hintVisible,
        hintY:direction>0?Math.max(0,h-hint-4):4,
        dotsFit:center-2.5>=top && center+2.5<=top+band};
}
