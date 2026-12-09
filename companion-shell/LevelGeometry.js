// SPDX-License-Identifier: MIT
.pragma library

// A logical coordinate always increases with the value, including RTL.
function logicalX(x, width, mirrored) {
    return mirrored ? width - x : x;
}
function clamp(value, low, high) {
    return Math.max(low, Math.min(high, value));
}
function fraction(x, width, mirrored) {
    return clamp(logicalX(x, width, mirrored) / Math.max(1, width), 0, 1);
}
function deltaFraction(dx, width, mirrored) {
    return (mirrored ? -dx : dx) / Math.max(1, width);
}
function fillStart(width, fillWidth, mirrored) {
    return mirrored ? width - fillWidth : 0;
}
function gripStart(width, fillWidth, gripWidth, inset, mirrored) {
    return mirrored ? width - fillWidth + inset : fillWidth - gripWidth - inset;
}
function wheelStep(remainder, delta, contact, atMin, atMax) {
    if (contact) return {steps: 0, remainder: 0};
    // Qt angleDelta is an integer in eighths of a degree. Keep that
    // unit until extracting whole 120-unit notches; fractional notches
    // accumulate rounding error (e.g. six 20-unit events).
    if (!Number.isSafeInteger(remainder) || Math.abs(remainder) >= 120
        || !Number.isSafeInteger(delta) || !Number.isSafeInteger(remainder + delta))
        return {steps: 0, remainder: 0};
    // An endpoint cannot store outward motion as debt against the next inward gesture.
    if ((atMin && remainder < 0) || (atMax && remainder > 0)) remainder = 0;
    const total = remainder + delta;
    if ((atMin && total < 0) || (atMax && total > 0)) return {steps: 0, remainder: 0};
    const steps = Math.trunc(total / 120);
    return {steps: steps || 0, remainder: total - steps * 120 || 0};
}

// The painted preview and the device observation have different owners.
// Acknowledgements may arrive during contact, but only older pending echoes
// are ignored. An external reading becomes the new write baseline.
function observationKind(level, sent, pending) {
    if (!Number.isFinite(level)) return "invalid";
    const near = amount => Math.abs(level - amount) <= 1;
    if (pending.length && !near(sent) && pending.some(near)) return "stale";
    return pending.length && near(sent) ? "ack" : "observed";
}


// One stream owns one unit/axis/inversion policy. Pixel data wins as a
// complete vector; never compare pixels on one axis with angles on another.
// A 40 logical-pixel step is a deliberate UI sensitivity, not a hardware unit.
function wheelStream(remainder, channel, angleX, angleY, pixelX, pixelY, inverted, contact, atMin=false, atMax=false) {
    const empty={steps:0,remainder:0,channel:""};
    if (contact || ![angleX,angleY,pixelX,pixelY].every(Number.isSafeInteger)) return empty;
    const pixels=pixelX!==0 || pixelY!==0;
    const x=pixels?pixelX:angleX, y=pixels?pixelY:angleY;
    const horizontal=Math.abs(x)>Math.abs(y);
    const delta=(horizontal?x:y)*(inverted===true?-1:1);
    // A hard endpoint must not bank movement that cannot change the value.
    if (!delta || (atMin && delta<0) || (atMax && delta>0)) return empty;
    const key=(pixels?"pixel":"angle")+":"+(horizontal?"x":"y")+":"+(inverted===true?"inverse":"normal");
    const threshold=pixels?40:120;
    let rest=channel===key && Number.isSafeInteger(remainder) && Math.abs(remainder)<threshold?remainder:0;
    // A reversal is new intent; don't require paying off stale movement.
    if (rest && Math.sign(rest)!==Math.sign(delta)) rest=0;
    // One faulty sample must not issue unbounded writes or leave a debt.
    const capped=clamp(delta,-8*threshold,8*threshold);
    const total=rest+capped;
    const steps=Math.trunc(total/threshold)||0;
    return {steps,remainder:Math.abs(delta)>8*threshold?0:(total-steps*threshold||0),channel:key};
}
function steppedValue(value,steps,from,to,step) {
    if (![value,steps,from,to,step].every(Number.isFinite) || to<from || step<=0 || !Number.isInteger(steps))
        return value;
    if (!steps) return value;
    const base=from+Math.round((value-from)/step)*step;
    return clamp(base+steps*step,from,to);
}
function rememberWrite(pending,amount) {
    // A repeated amount does not add information to observationKind.
    return pending.includes(amount)?pending:pending.concat([amount]);
}

// Readout geometry is logical, independent of RTL and of the painted fill.
// Reserve the full endpoint string, not just the current number, to avoid
// switching layouts while a finger is changing the level.
function readout(width, captionWidth, valueWidth, adaptive) {
    const w = Number.isFinite(width) ? Math.max(0, width) : 0;
    captionWidth = Number.isFinite(captionWidth) ? Math.max(0, captionWidth) : 0;
    valueWidth = Number.isFinite(valueWidth) ? Math.max(0, valueWidth) : 0;
    const margin = Math.min(14, w / 8);
    const icon = Math.min(22, Math.max(0, w - margin - 3 * Math.min(8, w / 8)));
    const leading = Math.min(w - Math.min(18, w / 8), margin + icon + Math.min(10, w / 8));
    const trailing = Math.min(18, w / 8);
    const gap = Math.min(8, w / 8);
    const available = Math.max(0, w - leading - trailing - gap);
    const stacked = (adaptive && w < 360) || captionWidth + valueWidth + 22 > available;
    const separate = stacked && captionWidth + valueWidth > available;
    return {stacked: stacked, separate: separate, margin: margin, icon: icon,
        leading: leading, trailing: trailing,
        captionWidth: Math.max(0, separate ? w - leading - trailing : available - valueWidth),
        valueWidth: Math.min(valueWidth, Math.max(0, w - 2 * trailing))};
}

// A sugar grip stretches along the vertical axis while retaining its
// rounded-capsule area. Reduced-motion state marks keep the ordinary width.
function gripWidth(height, elastic) {
    if (!Number.isFinite(height) || height <= 0) return 4;
    if (!elastic || height <= 20) return 4;
    const corner = 1 - Math.PI / 4;
    const area = 4 * 20 - corner * 16;
    const h = Math.min(26, height);
    return 2 * area / (h + Math.sqrt(h * h - 4 * corner * area));
}
function canInteract(visible, enabled, windowPresented) {
    return visible === true && enabled === true && windowPresented === true;
}
