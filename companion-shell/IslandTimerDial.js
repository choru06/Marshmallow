// SPDX-License-Identifier: MIT
.pragma library

// The compact dial is a reading, not another timer. Unknown data retains
// the ordinary glyph; completion and other activities keep their own icons.
function pose(kind, fraction, paused) {
    if (kind !== "timer" || !Number.isFinite(fraction) || fraction < 0 || fraction > 1)
        return null;
    return {fraction: fraction, sweep: fraction * 360, paused: paused === true};
}

// Clamp actual readings; decorative paint must never emit invalid geometry.
function trackGeometry(width, height, fraction) {
    const w = Number.isFinite(width) ? Math.max(0, width) : 0;
    const h = Number.isFinite(height) ? Math.max(0, height) : 0;
    const p = Number.isFinite(fraction) ? Math.min(1, Math.max(0, fraction)) : 0;
    const fill = w * p;
    return {width: fill, radius: Math.min(fill, h) / 2,
        highlightWidth: Math.max(0, fill - 6), highlightVisible: fill >= 8 && h >= 6};
}
