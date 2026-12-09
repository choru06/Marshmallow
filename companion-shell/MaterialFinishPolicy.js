// SPDX-License-Identifier: MIT
.pragma library

// Semantic colours and high-contrast palettes are authoritative. Decorative
// passes must never bypass the effective (including battery) quality policy.
function allowed(quality, highContrast, preserve, alpha) {
    return quality !== "simple" && highContrast !== true && preserve !== true
        && Number.isFinite(alpha) && alpha > 0;
}
function glass(quality, highContrast, reduceTransparency, preserve, alpha) {
    return allowed(quality, highContrast, preserve, alpha)
        && reduceTransparency !== true && alpha < 1;
}
// Keep a selected recipe's Canvas alive across strength edits. Qt's Canvas
// has an asynchronous backing store; clearing a disabled channel while the
// item is visible is safer than hiding/revealing it on every slider update.
function raster(quality, highContrast, preserve, alpha, material, decoration, effects) {
    if (!allowed(quality, highContrast, preserve, alpha)) return false;
    const base = ["pudding","glass","jelly","marshmallow","porcelain","paper","honey",
        "sorbet","knit","sticker","pearl"].includes(material);
    return base || decoration !== "none" || effects > 0;
}

// A visible Item in a hidden/minimized native window is not presented.
// Keep an existing raster alive, but never start a new decorative pass.
function presented(itemVisible, windowPresented) {
    return itemVisible === true && windowPresented === true;
}
function shadowRaster(presentation, quality, strength, quantizedDepth) {
    return presentation === true && quality !== "simple"
        && Number.isFinite(strength) && strength > 0
        && Number.isFinite(quantizedDepth) && quantizedDepth > 0;
}
