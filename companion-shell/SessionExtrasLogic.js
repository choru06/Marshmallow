// SPDX-License-Identifier: MIT
.pragma library

function addText(history, value) {
    if (typeof value !== "string" || !value.trim() || value.length > 32768 || value.includes("\u0000"))
        return history;
    return [value].concat(history.filter(item => item !== value)).slice(0, 40);
}

function validPower(value) {
    const allowed = ["power-saver", "balanced", "performance"];
    return !!value && Array.isArray(value.profiles) && value.profiles.every(p => allowed.includes(p))
        && new Set(value.profiles).size === value.profiles.length
        && (value.profiles.length ? value.profiles.includes(value.active) : value.active === "");
}

function validPalette(value) {
    return !!value && typeof value.accent === "string" && typeof value.tint === "string"
        && /^#[0-9a-f]{6}$/i.test(value.accent) && /^#[0-9a-f]{6}$/i.test(value.tint);
}
