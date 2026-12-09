// SPDX-License-Identifier: MIT
.pragma library

// Keep the placeholder readable while the ready image gains opacity.
// For overlapping opaque pixels, composed coverage is at least 23/27.
// This is a presentation model, not a claim about arbitrary image alpha.
function pose(ready, phase, fadeAllowed) {
    if (ready !== true) return {cover: 0, placeholder: 1};
    const t = fadeAllowed === true && Number.isFinite(phase)
        ? Math.max(0, Math.min(1, phase)) : 1;
    return {cover: t, placeholder: 1 - t * t};
}
