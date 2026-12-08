// SPDX-License-Identifier: MIT
.pragma library

function strength(value, fallback) {
    return typeof value === "number" && Number.isFinite(value)
        ? Math.max(0, Math.min(100, value)) / 100 : fallback;
}

// Reserve the entire central content strip plus two pixels on either side.
// Only the edge receives the finish; cramped or restricted tiles stay flat.
function profile(width, height, contentHeight, gloss, texture, restricted, hovered) {
    const flat = {enabled: false, edge: 0, light: 0, shade: 0};
    if (restricted || ![width, height, contentHeight].every(Number.isFinite)
            || width < 48 || height < 48 || contentHeight < 0) return flat;
    const edge = Math.min(5, height * 0.10, (height - contentHeight) / 2 - 2);
    const light = (hovered ? 0.24 : 0.19) * strength(gloss, 0.60);
    const shade = 0.18 * strength(texture, 0.45);
    if (edge < 2 || (light === 0 && shade === 0)) return flat;
    return {enabled: true, edge: edge, light: light, shade: shade};
}
