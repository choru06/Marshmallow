// SPDX-License-Identifier: MIT
.pragma library
.import "design.js" as Design

function bounded(value, fallback, min, max) {
    return typeof value === "number" && Number.isFinite(value)
        ? Math.max(min, Math.min(max, value)) : fallback;
}
// A restrained accent tint, never a bright glow. Stable palette colors are
// used instead of a control's animated pressed/hover fill.
function shadowRgb(accent, dark, highContrast) {
    var base = dark ? [0.035, 0.025, 0.04] : [0.20, 0.17, 0.20];
    var legacy = dark ? [9/255, 6/255, 10/255] : [81/255, 49/255, 60/255];
    if (highContrast) return dark ? [0.025, 0.025, 0.025] : [0.17, 0.17, 0.17];
    if (!accent || ![accent.r, accent.g, accent.b].every(function (v) {
        return typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1;
    })) return legacy;
    var amount = dark ? 0.035 : 0.18;
    return base.map(function (v, i) {
        return v + ([accent.r, accent.g, accent.b][i] - v) * amount;
    });
}
function paddingFor(depth) {
    var d = bounded(depth, 1, 0, 1.5);
    return Math.ceil((Design.elevation.panel.blur + Design.elevation.panel.y)
        * Math.max(1, d * 2 - 1)) + 1;
}
// Two normalized lobes share the existing nine nested silhouettes. A narrow
// contact core carries more of the budget at low elevation; a broad lobe
// carries it as the surface rises. Compute the kernels once, not per band.
function normalizedKernel(denominator) {
    var weights = [], sum = 0;
    for (var i = 0; i <= 8; ++i) {
        var weight = Math.exp(-i * i / denominator);
        weights.push(weight);
        sum += weight;
    }
    return weights.map(function (weight) { return weight / sum; });
}
var contactKernel = normalizedKernel(3.5);
var ambientKernel = normalizedKernel(38);

function elevationValues(depth, strength, padding) {
    var elevation = bounded(depth, 0, 0, 1.5);
    var low, high, t;
    if (elevation < 0.25) {
        low = {y: 0, blur: 0, opacity: 0};
        high = Design.elevation.pressed;
        t = elevation / 0.25;
    } else if (elevation < 0.55) {
        low = Design.elevation.pressed;
        high = Design.elevation.rest;
        t = (elevation - 0.25) / 0.30;
    } else {
        low = Design.elevation.rest;
        high = Design.elevation.panel;
        t = (elevation - 0.55) / 0.45;
    }
    var blur = low.blur + (high.blur - low.blur) * t;
    var offset = low.y + (high.y - low.y) * t;
    // A moving surface may reserve a fixed, smaller paddingDepth. Fit both
    // the blur and light displacement into that budget without resizing it.
    var room = Math.max(0, bounded(padding, 0, 0, 1000000) - 1);
    var fit = blur + offset > 0 ? Math.min(1, room / (blur + offset)) : 1;
    return {blur: blur * fit, offset: offset * fit,
        contactMix: 0.75 * (1 - Math.min(1, elevation)),
        opacity: bounded((low.opacity + (high.opacity - low.opacity) * t)
            * bounded(strength, 0, 0, 1), 0, 0, 1)};
}
function bandGeometry(width, height, radius, padding, values, band) {
    var index = Math.round(bounded(band, 0, 0, 8));
    var spread = index * values.blur / 8;
    var mix = bounded(values.contactMix, 0, 0, 1);
    var weight = ambientKernel[index] * (1 - mix) + contactKernel[index] * mix;
    // Translate the entire blurred silhouette by the same offset. The
    // gradient is transparent above the body, so don't push large bands down
    // a second time merely to hide their upper edge.
    return {x: padding - spread, y: padding + values.offset - spread,
        width: width + 2 * spread, height: height + 2 * spread,
        radius: Math.max(0, Math.min(radius, width / 2, height / 2)) + spread,
        opacity: 1 - Math.pow(1 - values.opacity, weight)};
}
function alphaAt(y, padding, height) {
    var t = bounded((y - padding) / Math.max(1, height), 0, 0, 1);
    return t <= 0.45 ? 0.35 * t / 0.45 : 0.35 + 0.65 * (t - 0.45) / 0.55;
}

// The experimental moving trail is decorative, not the semantic shadow.
// Effective graphics quality includes battery economy; direct callers must
// respect accessibility even when a motion recipe still supplies strength.
function trailAllowed(theme, quality, presentation, strength) {
    return presentation === true && quality !== "simple"
        && Number.isFinite(strength) && strength > 0
        && (!theme || (theme.highContrast !== true && theme.reduceTransparency !== true
            && theme.reducedMotion !== true && theme.animationsEnabled !== false && theme.motionEnabled !== false));
}
