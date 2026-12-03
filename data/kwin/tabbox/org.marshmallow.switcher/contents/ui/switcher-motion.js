// SPDX-License-Identifier: MIT
.pragma library
function phase(value) {
    return Number.isFinite(value) ? Math.max(0, Math.min(1, value)) : 1;
}
function duration(platform, cap) {
    return Number.isFinite(platform) && platform > 0 ? Math.round(Math.min(platform, cap)) : 0;
}
function entryOpacity(progress) { return 0.72 + 0.28 * phase(progress); }
function thumbnailScale(progress) { return 0.965 + 0.035 * phase(progress); }
function markerScale(progress) { return 0.65 + 0.35 * phase(progress); }
