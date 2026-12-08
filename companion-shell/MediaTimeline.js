// SPDX-License-Identifier: MIT
.pragma library

// All coordinates are relative to the slider's padded content box. The
// rail spans the legal handle centers, not the handle's outside edges.
function geometry(available, handle, fraction, mirrored) {
    const width = Number.isFinite(available) ? Math.max(0, available) : 0;
    const size = Number.isFinite(handle) ? Math.max(0, Math.min(width, handle)) : 0;
    const p = Number.isFinite(fraction) ? Math.max(0, Math.min(1, fraction)) : 0;
    const railX = size / 2;
    const railWidth = width - size;
    const fillWidth = railWidth * p;
    const handleX = mirrored ? railWidth - fillWidth : fillWidth;
    return {handleSize: size, handleX, center: railX + handleX, railX, railWidth,
        fillX: railX + (mirrored ? railWidth - fillWidth : 0), fillWidth};
}

function showOrigin(editing, observed, preview) {
    return editing === true && !!observed && !!preview && observed.railWidth > 0
        && Math.abs(observed.center - preview.center) >= preview.handleSize * 0.65 + 2;
}

// Use the exact positive duration, even for sub-second sound clips. A
// duration change invalidates the old coordinate system, not just its end.
function sliderEnd(duration) {
    return Number.isFinite(duration) && duration > 0 ? duration : 1;
}
function validDestination(pressedDuration, currentDuration, destination) {
    return Number.isFinite(currentDuration) && currentDuration > 0
        && pressedDuration === currentDuration && Number.isFinite(destination)
        && destination >= 0 && destination <= currentDuration;
}
