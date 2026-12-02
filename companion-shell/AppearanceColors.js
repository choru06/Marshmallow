.pragma library

// sRGB luminance and contrast follow WCAG's definition. This is a calculation
// for the specified opaque shell surfaces, not a claim about arbitrary wallpaper.
// https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html
function normalizeHex(value) {
    if (typeof value !== "string") return "";
    var text = value.trim().toLowerCase();
    return /^#[0-9a-f]{6}$/.test(text) ? text : "";
}
function channels(value) {
    var text = normalizeHex(String(value));
    return text ? [parseInt(text.slice(1, 3), 16), parseInt(text.slice(3, 5), 16), parseInt(text.slice(5, 7), 16)] : null;
}
function encode(values) {
    return "#" + values.map(function (value) {
        return Math.max(0, Math.min(255, Math.round(value))).toString(16).padStart(2, "0");
    }).join("");
}
function blend(from, to, amount) {
    var a = channels(from), b = channels(to);
    if (!a || !b) return normalizeHex(String(from)) || normalizeHex(String(to)) || "#000000";
    var ratio = typeof amount === "number" && Number.isFinite(amount) ? Math.max(0, Math.min(1, amount)) : 0;
    return encode(a.map(function (value, index) { return value * (1 - ratio) + b[index] * ratio; }));
}
function luminance(value) {
    var rgb = channels(value);
    if (!rgb) return 0;
    var linear = rgb.map(function (channel) {
        var s = channel / 255;
        return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}
function contrast(first, second) {
    if (!channels(first) || !channels(second)) return 1;
    var a = luminance(first), b = luminance(second);
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}
function minimumContrast(color, surfaces) {
    return Math.min.apply(null, surfaces.map(function (surface) { return contrast(color, surface); }));
}
function resolveAccent(seed, surfaces, minimum) {
    var source = normalizeHex(String(seed)) || "#934358";
    var grounds = Array.isArray(surfaces) && surfaces.length ? surfaces : ["#ffffff"];
    var required = typeof minimum === "number" && Number.isFinite(minimum) ? Math.max(1, Math.min(21, minimum)) : 4.5;
    var best = source, bestRatio = minimumContrast(source, grounds);
    if (bestRatio >= required) return source;
    // Search both lightness directions, taking the smallest adjustment that
    // passes on every supplied surface. Whole sRGB channel steps stay stable.
    for (var step = 1; step <= 255; step++) {
        var dark = blend(source, "#000000", step / 255);
        var light = blend(source, "#ffffff", step / 255);
        var darkRatio = minimumContrast(dark, grounds);
        var lightRatio = minimumContrast(light, grounds);
        if (darkRatio >= required || lightRatio >= required)
            return darkRatio >= lightRatio ? dark : light;
        if (darkRatio > bestRatio) { best = dark; bestRatio = darkRatio; }
        if (lightRatio > bestRatio) { best = light; bestRatio = lightRatio; }
    }
    // Conflicting arbitrary surfaces may have no common solution. Shell
    // palettes have one lightness family; callers can inspect the returned ratio.
    return best;
}
function paletteAccent(seed, palette) {
    palette = palette || {};
    var source = normalizeHex(String(seed)) || normalizeHex(String(palette.berry)) || "#934358";
    var paper = normalizeHex(String(palette.paper)) || "#ffffff";
    var card = normalizeHex(String(palette.card)) || paper;
    var tint = blend(paper, source, luminance(paper) < 0.35 ? 0.20 : 0.16);
    var grounds = [paper, card, tint];
    var accent = resolveAccent(source, grounds, 4.5);
    return {accent: accent, tint: tint, contrast: minimumContrast(accent, grounds), adjusted: accent !== source};
}
