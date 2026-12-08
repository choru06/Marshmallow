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
