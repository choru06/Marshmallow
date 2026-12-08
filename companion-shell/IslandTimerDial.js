// SPDX-License-Identifier: MIT
.pragma library

// The compact dial is a reading, not another timer. Unknown data retains
// the ordinary glyph; completion and other activities keep their own icons.
function pose(kind, fraction, paused) {
    if (kind !== "timer" || !Number.isFinite(fraction) || fraction < 0 || fraction > 1)
        return null;
    return {fraction: fraction, sweep: fraction * 360, paused: paused === true};
}
