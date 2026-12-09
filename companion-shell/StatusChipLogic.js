// SPDX-License-Identifier: MIT
.pragma library

function kind(status) {
    return ["saving", "applied", "failed"].includes(status) ? status : "";
}
function animateSaving(status, active, presentation, ambient, highContrast) {
    return status === "saving" && active === true && presentation === true
        && ambient === true && highContrast !== true;
}
// One phase, three beads. Preserve the projected area through each pulse.
function beadPose(phase, index, amplitude, travel, enabled) {
    if (!enabled || !Number.isFinite(phase) || !Number.isInteger(index) || index < 0 || index > 2)
        return {xScale:1, yScale:1, lift:0};
    const local = ((phase-index)%3+3)%3;
    const pulse = local <= 1 ? Math.sin(Math.PI * local)**2 : 0;
    const stretch = Number.isFinite(amplitude) ? Math.max(0,Math.min(0.25,amplitude)) : 0;
    const height = Number.isFinite(travel) ? Math.max(0,Math.min(3,travel)) : 0;
    const y = 1 + pulse * stretch;
    return {xScale:1/y, yScale:y, lift:pulse*height};
}

// A success receipt earns a complete reading window only while presented.
function shouldRest(status, rested, presentation, milliseconds, settled) {
    return status === "applied" && !rested && presentation === true && settled === true
        && Number.isFinite(milliseconds) && milliseconds > 0;
}
