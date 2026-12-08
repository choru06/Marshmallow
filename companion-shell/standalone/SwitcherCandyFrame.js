// SPDX-License-Identifier: MIT
.pragma library

// A schematic of the observed window, not a screenshot. Keep its aspect
// ratio; if the slot cannot fit a recognizable app icon, retain the icon.
function pose(width, slot, geometry) {
    if (![width, slot].every(Number.isFinite) || width <= 0 || slot < 48
            || !geometry || ![geometry.width, geometry.height].every(Number.isFinite)
            || geometry.width <= 0 || geometry.height <= 0) return null;
    const ratio = geometry.width / geometry.height;
    if (!Number.isFinite(ratio) || ratio <= 0) return null;
    const maxWidth = Math.min(width, slot * 1.65);
    const height = Math.min(slot - 3, maxWidth / ratio);
    const frameWidth = height * ratio;
    const icon = Math.floor(Math.min(42, frameWidth - 8, height - 12));
    if (icon < 22) return null;
    return {width: frameWidth, height: height, icon: icon};
}
