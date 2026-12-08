// SPDX-License-Identifier: MIT
.pragma library

// Repeated motifs are distributed across the whole straight edge, even
// when the count is capped on a large display. One plan per edge, no
// per-pixel or per-frame sampling. All values are logical pixels.
function edgePlan(length, margin, pitch, cap, detailed) {
    if (![length, margin, pitch, cap].every(Number.isFinite) ||
            length <= 0 || margin < 0 || pitch <= 0 || cap < 1)
        return {count: 0, start: 0, step: 0};
    var span = length - 2 * margin;
    if (span <= 0) return {count: 0, start: 0, step: 0};
    var spacing = pitch * (detailed ? 1 : 1.6);
    var budget = Math.min(96, Math.max(1, Math.floor(cap * (detailed ? 1 : 0.5))));
    var count = Math.min(budget, Math.floor(span / spacing));
    if (count < 1) return {count: 0, start: 0, step: 0};
    var step = span / count;
    return {count: count, start: margin + step / 2, step: step};
}
