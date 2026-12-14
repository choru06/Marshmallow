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
function texturedMaterial(material) {
    return ["pudding","glass","jelly","marshmallow","porcelain","paper","honey",
        "sorbet","knit","sticker","pearl"].includes(material);
}
function raster(quality, highContrast, preserve, alpha, material, decoration, effects) {
    if (!allowed(quality, highContrast, preserve, alpha)) return false;
    return texturedMaterial(material) || decoration !== "none" || effects > 0;
}
function amount(value) {
    return Number.isFinite(value) ? Math.max(0,Math.min(1,value)) : 0;
}
function channels(material, decoration, layers, gloss, texture, ornaments, strength, width, height) {
    const geometry = Number.isFinite(width) && Number.isFinite(height) && width > 0 && height > 0;
    const base = geometry && texturedMaterial(material) && (amount(gloss) > 0 || amount(texture) > 0);
    const detail = geometry && width >= 100 && height >= 72
        && typeof decoration === "string" && decoration !== "" && decoration !== "none" && amount(ornaments) > 0;
    const active = geometry && amount(strength) > 0 && Array.isArray(layers)
        ? layers.slice(0,2) : [];
    return {material:base ? material : "",gloss:base ? amount(gloss) : 0,texture:base ? amount(texture) : 0,
        decoration:detail ? decoration : "none",ornaments:detail ? amount(ornaments) : 0,
        layers:active,strength:active.length ? amount(strength) : 0};
}
function contributes(state) {
    return state.material !== "" || state.decoration !== "none" || state.layers.length > 0;
}
// No paint key is needed while all optical channels are visually dormant.
// The first nonempty -> empty transition still queues a mandatory clear.
function paintKey(state, filled, dark, accent, tint, ink, detailed) {
    return filled && contributes(state)
        ? JSON.stringify([state,dark,String(accent),String(tint),String(ink),detailed]) : "";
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
