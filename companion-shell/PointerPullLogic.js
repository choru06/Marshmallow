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
