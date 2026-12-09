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

// A round 2px stroke at a 7px radius extends past each centerline
// endpoint by asin(1/7). Compensate both caps, otherwise tiny readings
// look several percent complete and the last gap closes too early.
// A growing sugar bead covers the sub-cap interval continuously.
function ringPose(sweep) {
    const angle = Number.isFinite(sweep) ? Math.max(0, Math.min(360, sweep)) : 0;
    const radius = 7;
    const cap = Math.asin(1 / radius) * 180 / Math.PI;
    if (angle <= 0 || angle >= 360)
        return {kind: angle <= 0 ? "empty" : "full", start: -90, sweep: 0,
            dotX: 9, dotY: 2, diameter: 0};
    if (angle <= 2 * cap) {
        const mid = angle * Math.PI / 360;
        return {kind: "bead", start: -90, sweep: 0, dotX: 9 + radius * Math.sin(mid),
            dotY: 9 - radius * Math.cos(mid), diameter: 2 * radius * Math.sin(mid)};
    }
    return {kind: "arc", start: -90 + cap, sweep: angle - 2 * cap,
        dotX: 9, dotY: 2, diameter: 0};
}
