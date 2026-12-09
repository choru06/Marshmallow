// SPDX-License-Identifier: MIT
.pragma library

// A capsule stretched horizontally redistributes its projected area.
function clamp(value, low, high) {
    return Number.isFinite(value) ? Math.max(low, Math.min(high, value)) : low;
}
function gripPose(progress, stretch, availableWidth, availableHeight) {
    // Existing unconstrained geometry is the reference. Shrink the whole
    // capsule only when even its rest pose cannot fit, then conserve that
    // smaller area while stretching inside the real paint budget.
    const w = availableWidth === undefined ? 64 : Math.max(0, Number.isFinite(availableWidth) ? availableWidth : 0);
    const h = availableHeight === undefined ? 5 : Math.max(0, Number.isFinite(availableHeight) ? availableHeight : 0);
    const fit = Math.min(1, w / 44, h / 5);
    if (fit <= 0) return {width: 0, height: 0};
    const width = Math.min(w, fit * (44 + 20 * clamp(progress, 0, 1) * clamp(stretch / 0.035, 0, 1)));
    const corner = 1 - Math.PI / 4;
    const area = (44 * 5 - corner * 25) * fit * fit;
    const height = 2 * area / (width + Math.sqrt(width * width - 4 * corner * area));
    return {width: width, height: height};
}
// Choose the half away from the instruction; the grip stays within its
// fixed hit rectangle. Position depends on actual content geometry.
function gripY(height, gripHeight, direction, reveal) {
    const rest = Math.max(0, (height - gripHeight) / 2);
    const inset = Math.min(8, rest);
    const active = direction > 0 ? inset : Math.max(0, height - gripHeight - inset);
    return rest + (active - rest) * clamp(reveal, 0, 1);
}

// Ready is the recognizer's release candidate, not animated progress.
function detentPose(availableWidth, gripWidth, ready) {
    const width = Number.isFinite(gripWidth) ? Math.max(0, gripWidth) + 18 : 0;
    return {visible: ready === true && width > 18
        && Number.isFinite(availableWidth) && availableWidth >= width, width: width};
}

// The text gets a stable slot, even while the live instruction changes.
// 8px upper inset + 5px rest grip + 7px gap + 4px lower inset.
function requiredHeight(hintHeight) {
    return Math.max(48, 24 + Math.ceil(Number.isFinite(hintHeight) ? Math.max(0, hintHeight) : 0));
}
function hintPose(height, hintHeight, gripTop, gripHeight, direction) {
    if (![height,hintHeight,gripTop,gripHeight].every(Number.isFinite)
            || height <= 0 || hintHeight <= 0 || gripHeight <= 0)
        return {y: 0, fits: false};
    const y = direction > 0 ? height - hintHeight - 4 : 4;
    const fits = y >= 0 && y + hintHeight <= height &&
        (direction > 0 ? gripTop + gripHeight + 4 <= y : y + hintHeight + 4 <= gripTop);
    return {y: Math.max(0,y), fits: fits};
}

// Keep instruction and painted grip in disjoint bands, even if a caller
// constrains the target below its measured implicit height. Only paint shrinks.
function gripLayout(width, height, pose, direction, reveal, hintHeight, active, presented) {
    const w = Number.isFinite(width) ? Math.max(0, width) : 0;
    const h = Number.isFinite(height) ? Math.max(0, height) : 0;
    const hint = Number.isFinite(hintHeight) ? Math.max(0, hintHeight) : 0;
    const visible = presented !== false;
    const phase = visible ? clamp(reveal, 0, 1) : 0;
    const fits = w > 0 && hint > 0 && h >= hint + 8;
    const hintVisible = visible && active === true && fits;
    // The action hint disappears immediately on release, but its occupied
    // paint band follows the same recovery phase as the capsule. This
    // preserves the painted pose when a large caption has compressed it.
    const reserved = visible && fits ? (hint + 8) * (active === true ? 1 : phase) : 0;
    const band = h - reserved;
    const top = direction > 0 ? 0 : reserved;
    const scale = pose.width > 0 && pose.height > 0
        ? Math.max(0, Math.min(1, w / pose.width, band / pose.height)) : 0;
    const gw = pose.width * scale, gh = pose.height * scale;
    const y = top + gripY(band, gh, direction, phase);
    const center = y + gh / 2;
    return {width: gw, height: gh, y: y, hintVisible: hintVisible,
        hintY: direction > 0 ? Math.max(0, h - hint - 4) : 4,
        dotsFit: center - 2.5 >= top && center + 2.5 <= top + band};
}

// The two sugar grains report the recognizer's real state, never an
// interpolated progress or a guessed hold completion time.
function detentFeedback(availableWidth, gripWidth, bandFits, active, waiting, ready) {
    const kind = active === true && bandFits === true
        ? (ready === true ? "ready" : waiting === true ? "waiting" : "") : "";
    const pose = detentPose(availableWidth, gripWidth, kind !== "");
    return {kind: pose.visible ? kind : "", width: pose.width, visible: pose.visible};
}

// Place diffuse light in the straight portion of the capsule, not across
// its rounded ends. On a constrained hint band omit subpixel decoration.
function gripOptics(width, height, progress, gloss, rich) {
    const w = Number.isFinite(width) ? Math.max(0, width) : 0;
    const h = Number.isFinite(height) ? Math.max(0, height) : 0;
    const strength = clamp(gloss, 0, 1);
    const p = clamp(progress, 0, 1);
    if (rich !== true || strength <= 0 || h < 3 || w < h + 6)
        return {visible:false,x:0,y:0,width:0,height:0,opacity:0};
    const line = (w - h - 2) * (0.55 + 0.3 * p);
    return {visible:true,x:(w-line)/2,y:h*0.16,width:line,height:Math.min(1.25,h*0.26),
        opacity:strength*(0.36+0.18*p)};
}
