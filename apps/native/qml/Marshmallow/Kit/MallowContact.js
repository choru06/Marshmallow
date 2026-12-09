// SPDX-License-Identifier: MIT
.pragma library

function strength(value) {
    return Number.isFinite(value) ? Math.max(0, Math.min(100, value)) / 100 : 0;
}
function position(x, y, width, height) {
    function axis(value, extent) {
        return Number.isFinite(value) && Number.isFinite(extent) && extent > 0
            ? Math.max(0, Math.min(1, value / extent)) : 0.5;
    }
    return {x: axis(x, width), y: axis(y, height)};
}
function allowed(active, spatial, tactile, material, width, height, gloss, texture) {
    return active === true && spatial === true && tactile === true && material === true
        && Number.isFinite(width) && width >= 8 && Number.isFinite(height) && height >= 8
        && (strength(gloss * 100) > 0 || strength(texture * 100) > 0);
}
