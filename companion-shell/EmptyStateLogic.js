// SPDX-License-Identifier: MIT
.pragma library

function size(value) { return Number.isFinite(value) ? Math.max(0, value) : 0; }
// The empty illustration is centered only when everything fits. Otherwise
// the reading area begins at the top and the complete action can be reached.
function readingExtent(viewport, content) {
    const height = Math.max(size(viewport), size(content));
    return {height:height, top:(height-size(content))/2};
}
function unit(value) { return Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : 1; }
function decorationPose(reveal, effect, spatial, fade, travel) {
    const r = unit(reveal), f = unit(effect);
    return {mascotScale:spatial ? 0.9+0.1*r : 1,
        mascotY:spatial ? -(1-r)*size(travel) : 0,
        messageY:spatial ? (1-unit(r*1.35-0.35))*size(travel) : 0,
        mascotOpacity:fade ? f : 1,
        messageOpacity:fade ? unit(f*1.35-0.35) : 1};
}

// Keep the 76x60 illustration proportionate. Reserve the action's 48px
// minimum before cosmetic margins, and never let a compact layout enlarge
// its illustration beyond the nominal artwork.
function layout(width,padding,minimumAction) {
    const w=size(width), min=size(minimumAction);
    const p=Math.min(size(padding),Math.max(0,(w-min)/2));
    const inner=Math.max(0,w-2*p);
    const mascotWidth=Math.min(76,inner);
    return {padding:p,innerWidth:inner,mascotWidth:mascotWidth,mascotHeight:60*mascotWidth/76};
}
function safePose(reveal,effect,spatial,fade,travel,topRoom,actionRoom) {
    const p=decorationPose(reveal,effect,spatial,fade,travel);
    p.mascotY=Math.max(p.mascotY,-size(topRoom));
    p.messageY=Math.min(p.messageY,size(actionRoom));
    return p;
}
