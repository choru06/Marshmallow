function tintPixel(r, g, b, a, x, y, accent) {
    // Normalized regions contain the hair bows, chest bow and boot ribbons.
    const accessory = (x > 0.66 && x < 0.84 && y > 0.13 && y < 0.35)
        || (x > 0.47 && x < 0.63 && y > 0.43 && y < 0.56)
        || (x > 0.04 && x < 0.25 && y > 0.57 && y < 0.72)
        || (x > 0.75 && x < 0.96 && y > 0.57 && y < 0.72)
        || (x > 0.32 && x < 0.66 && y > 0.77 && y < 0.85);
    const max = Math.max(r, g, b), min = Math.min(r, g, b);
    if (!accessory || a === 0 || max > 195 || max - min > 24)
        return [r, g, b, a];
    // Preserve the original highlights and folds by blending toward a
    // luminance-scaled accent, instead of covering the illustration.
    const light = (r + g + b) / (3 * 128);
    return [r * 0.52 + Math.min(255, accent[0] * light) * 0.48,
            g * 0.52 + Math.min(255, accent[1] * light) * 0.48,
            b * 0.52 + Math.min(255, accent[2] * light) * 0.48, a];
}
if (typeof module !== "undefined") module.exports = { tintPixel };
