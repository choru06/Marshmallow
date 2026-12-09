// SPDX-License-Identifier: MIT
.pragma library

// A logical coordinate always increases with the value, including RTL.
function logicalX(x, width, mirrored) {
    return mirrored ? width - x : x;
}
function clamp(value, low, high) {
    return Math.max(low, Math.min(high, value));
}
function fraction(x, width, mirrored) {
    return clamp(logicalX(x, width, mirrored) / Math.max(1, width), 0, 1);
}
function deltaFraction(dx, width, mirrored) {
    return (mirrored ? -dx : dx) / Math.max(1, width);
}
function fillStart(width, fillWidth, mirrored) {
    return mirrored ? width - fillWidth : 0;
}
function gripStart(width, fillWidth, gripWidth, inset, mirrored) {
    return mirrored ? width - fillWidth + inset : fillWidth - gripWidth - inset;
}
function wheelStep(remainder, delta, contact) {
    if (contact) return {steps: 0, remainder: 0};
    const total = remainder + delta / 120;
    const steps = total > 0 ? Math.floor(total) : Math.ceil(total);
    return {steps: steps || 0, remainder: total - steps || 0};
}

// The painted preview and the device observation have different owners.
// Acknowledgements may arrive during contact, but only older pending echoes
// are ignored. An external reading becomes the new write baseline.
function observationKind(level, sent, pending) {
    if (!Number.isFinite(level)) return "invalid";
    const near = amount => Math.abs(level - amount) <= 1;
    if (pending.length && !near(sent) && pending.some(near)) return "stale";
    return pending.length && near(sent) ? "ack" : "observed";
}
