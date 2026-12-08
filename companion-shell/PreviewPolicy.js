// SPDX-License-Identifier: MIT
.pragma library
.import "ThemeCatalog.js" as Catalog

// A recipe is a partial appearance draft: it must preserve accessibility
// preferences. An explicit value in a complete draft is authoritative.
function options(draft, highContrast, reduceTransparency) {
    const next = Object.assign({}, draft || {});
    if (typeof next.highContrast !== "boolean") next.highContrast = highContrast === true;
    if (typeof next.reduceTransparency !== "boolean") next.reduceTransparency = reduceTransparency === true;
    return next;
}
function mode(values) {
    return ["palette","accent","custom"].includes(values.colorMode) ? values.colorMode
        : values.customColorsEnabled === true ? "custom" : values.accentMode === "custom" ? "accent" : "palette";
}
function glassInk(values) {
    return !values.highContrast && mode(values) === "palette"
        && [undefined].concat(Catalog.surfaceRoles).some(role =>
            Catalog.isTranslucent(Catalog.effectiveMaterial(values, role)));
}
