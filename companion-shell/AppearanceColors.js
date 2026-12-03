.pragma library

// Only the helpers the live UI uses. The accent search itself is
// ThemeCatalog.resolvePalette, the one the shell and every preview share.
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
