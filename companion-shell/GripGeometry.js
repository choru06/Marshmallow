// SPDX-License-Identifier: MIT
.pragma library

// A capsule stretched horizontally redistributes its projected area.
function clamp(value, low, high) {
    return Number.isFinite(value) ? Math.max(low, Math.min(high, value)) : low;
}
function gripPose(progress, stretch) {
    const width = 44 + 20 * clamp(progress, 0, 1) * clamp(stretch / 0.035, 0, 1);
    const corner = 1 - Math.PI / 4;
    const area = 44 * 5 - corner * 25;
    const height = 2 * area / (width + Math.sqrt(width * width - 4 * corner * area));
    return {width: width, height: height};
}
// Choose the half away from the instruction; the grip stays within its
// fixed hit rectangle. Position depends on actual content geometry.
function gripY(height, gripHeight, direction, reveal) {
    const rest = Math.max(0, (height - gripHeight) / 2);
    const inset = Math.min(8, rest);
    const active = direction > 0 ? inset : Math.max(0, height - gripHeight - inset);
    return rest + (active - rest) * clamp(reveal, 0, 1);
}

// Ready is the recognizer's release candidate, not animated progress.
function detentPose(availableWidth, gripWidth, ready) {
    const width = Number.isFinite(gripWidth) ? Math.max(0, gripWidth) + 18 : 0;
    return {visible: ready === true && width > 18
        && Number.isFinite(availableWidth) && availableWidth >= width, width: width};
}
