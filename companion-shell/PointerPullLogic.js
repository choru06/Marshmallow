// SPDX-License-Identifier: MIT
.pragma library

// Keep the painted displacement within a circular budget, including an
// overshooting custom release curve. Never change the actual input plane.
function boundedOffset(x, y, limit) {
    var cap = Number.isFinite(limit) ? Math.max(0, Math.min(6, limit)) : 0;
    if (!Number.isFinite(x) || !Number.isFinite(y) || cap === 0)
        return {x: 0, y: 0};
    var length = Math.hypot(x, y);
    if (!Number.isFinite(length)) return {x: 0, y: 0};
    var scale = length > cap ? cap / length : 1;
    return {x: x * scale, y: y * scale};
}

// Recontact starts from the actual painted position, not the rest pose.
// The weight is identical to the original rubber-band curve when anchor=0.
// A convex blend stays bounded even for a reversal or a new press mid-rebound.
function followOffset(anchorX, anchorY, dx, dy, limit) {
    var cap = Number.isFinite(limit) ? Math.max(0, Math.min(6, limit)) : 0;
    var anchor = boundedOffset(anchorX, anchorY, cap);
    if (!Number.isFinite(dx) || !Number.isFinite(dy)) return anchor;
    var length = Math.hypot(dx, dy);
    if (!Number.isFinite(length) || length === 0) return anchor;
    var weight = length / (14 + length);
    return boundedOffset(anchor.x * (1 - weight) + (dx / length) * cap * weight,
        anchor.y * (1 - weight) + (dy / length) * cap * weight, cap);
}


// Paint-only sugar skin. A contact near an edge compresses that edge into
// shade and exposes the opposite edge to diffuse light. Centre/keyboard
// contacts retain the original gravity-lit rim. No new clock or hit geometry.
function contactRimPose(x, y, pressure, hover, gloss, texture) {
    function unit(value, fallback) {
        return Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : fallback;
    }
    function ease(value) {
        return value * value * (3 - 2 * value);
    }
    var p = unit(pressure, 0), h = unit(hover, 0);
    var g = unit(gloss, 0), t = unit(texture, 0);
    var dx = 2 * unit(x, 0.5) - 1, dy = 2 * unit(y, 0.5) - 1;
    // Only a bottom contact reverses the default vertical light direction.
    // A smooth, limited crossfade avoids a hard seam at the centre.
    var bottom = 0.8 * ease(Math.max(0, dy));
    var side = ease(Math.abs(dx)) * p;
    return {
        topLight: g * (0.45 * h + 0.42 * p * bottom),
        topShade: t * 0.32 * p * (1 - bottom),
        bottomLight: g * 0.42 * p * (1 - bottom),
        bottomShade: t * (0.20 * h + 0.32 * p * bottom),
        leftLight: dx > 0 ? g * 0.26 * side : 0,
        leftShade: dx < 0 ? t * 0.24 * side : 0,
        rightLight: dx < 0 ? g * 0.26 * side : 0,
        rightShade: dx > 0 ? t * 0.24 * side : 0
    };
}

// A presentation boundary retires the old contact until BOTH the control
// and passive observer have reported release. Merely becoming usable
// again is not a new press. The policy is independent of spatial motion.
function holdState(retired,usable,contact,observed) {
    if (!usable || retired)
        return {retired:!!(contact||observed),intent:"release"};
    return {retired:false,intent:contact?"acquire":observed?"keep":"release"};
}
