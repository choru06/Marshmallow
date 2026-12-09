// SPDX-License-Identifier: MIT
.pragma library

// Shape, not colour alone, distinguishes launch, running and foreground.
function marker(count, front, pending) {
    const running = Number.isFinite(count) && count >= 1;
    const multi = running && count >= 2;
    const outline = !running && pending === true;
    return {width: multi ? (front ? 16 : 6) : running ? (front ? 22 : 14) : outline ? 8 : 4,
        multi: multi, outline: outline, opacity: running || outline ? 1 : 0};
}

function primaryOffset(multi) { return multi ? -5 : 0; }
function secondaryOffset(primaryWidth) { return primaryWidth / 2 + 2; }

// The second bead grows from the first bead's edge; the whole silhouette
// stays centered even when the width spring is interrupted mid-flight.
function splitPose(primaryWidth, phase) {
    const w = Number.isFinite(primaryWidth) ? Math.max(0, primaryWidth) : 0;
    const p = Number.isFinite(phase) ? Math.max(0, Math.min(1, phase)) : 0;
    return {progress: p, primary: -5 * p || 0, secondary: w / 2 + 2 * p,
        dotWidth: 6 * p};
}

// Keep the resting icon inside its slot even at maximum hover. The existing
// press spring and pointer-follow motion remain independent of this pose.
function hoverPose(presence, width, height, iconSize) {
    if (![presence, width, height, iconSize].every(Number.isFinite) || iconSize <= 0)
        return {lift: 0, scale: 1};
    const amount = Math.max(0, Math.min(1, presence));
    const room = Math.max(0, (Math.min(width, height) - iconSize) / 2);
    const lift = Math.min(3, room * 0.65);
    const growth = Math.min(0.06, 2 * (room - lift) / iconSize);
    return {lift: lift * amount, scale: 1 + growth * amount};
}
