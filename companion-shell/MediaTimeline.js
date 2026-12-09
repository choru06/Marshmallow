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

// A bounded stretch between the observed and proposed positions. No extra
// motion track: the two legal handle centers remain the only position writers.
function previewRibbon(active, observed, preview, elastic) {
    if (!observed || !preview
            || ![observed.center, observed.railWidth, observed.railX,
                 preview.center, preview.railWidth, preview.railX, preview.handleSize].every(Number.isFinite)
            || observed.railX !== preview.railX || observed.railWidth !== preview.railWidth
            || !showOrigin(active, observed, preview))
        return {visible: false, x: 0, width: 0, height: 8};
    const x = Math.min(observed.center, preview.center);
    const width = Math.abs(observed.center - preview.center);
    if (x < observed.railX || x + width > observed.railX + observed.railWidth + 1e-9)
        return {visible: false, x: 0, width: 0, height: 8};
    return {visible: true, x, width, height: elastic === true ? 8 + Math.min(6, width / 24) : 8};
}

// A minimized native window can retain Item.visible and an old grab.
function canInteract(visible, enabled, windowPresented, seekable, durationKnown) {
    return visible === true && enabled === true && windowPresented === true
        && seekable === true && durationKnown === true;
}
function canCommit(active, invalidated, moved, sameMedia, sameTrack, pressedDuration, duration, destination) {
    return active === true && invalidated === false && moved === true
        && sameMedia === true && sameTrack === true
        && validDestination(pressedDuration, duration, destination);
}
