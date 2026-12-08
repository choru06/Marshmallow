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
function raster(quality, highContrast, preserve, alpha, material, gloss, texture,
                decoration, ornaments, effects, strength, width, height) {
    if (!allowed(quality, highContrast, preserve, alpha) || !(width > 0 && height > 0)) return false;
    const base = ["pudding","glass","jelly","marshmallow","porcelain","paper","honey",
        "sorbet","knit","sticker","pearl"].includes(material) && (gloss > 0 || texture > 0);
    const ornament = width >= 100 && height >= 72 && decoration !== "none" && ornaments > 0;
    return base || ornament || (effects > 0 && strength > 0);
}
