// SPDX-License-Identifier: MIT
.pragma library

function hand(value) { return value === "left" || value === "right" ? value : "off"; }

// Keep logical pixels unchanged: this is a layout, not screen magnification.
// Only known scrollable sheets get a shorter viewport on tall displays.
function availableHeight(width, height, inset, mode, page, minimum) {
    const available = Math.max(1, height - 2 * inset);
    if (hand(mode) === "off" || width >= height || height < 720
            || (page !== "controls" && page !== "appearance")) return available;
    const floor = Math.max(560, Number.isFinite(minimum) ? minimum : 0);
    return Math.min(available, Math.max(floor, Math.floor(height * 0.64)));
}

function horizontal(width, panelWidth, inset, mode, fallback) {
    const max = Math.max(0, width - panelWidth);
    if (hand(mode) === "left") return Math.min(max, Math.max(0, inset));
    if (hand(mode) === "right") return Math.max(0, max - Math.max(0, inset));
    return fallback;
}
