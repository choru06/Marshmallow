// SPDX-License-Identifier: MIT
.pragma library
// The painted capsule's area is w*h-(1-pi/4)*h*h, not its bounding box.
function pose(position, trackWidth, diameter, stretch) {
    const travel = Math.max(0, trackWidth - diameter - 8);
    const phase = travel > 0 ? Math.max(0, Math.min(1, (position - 4) / travel)) : 0;
    const amount = Math.min(0.22, Math.max(0, stretch) * 4) * 4 * phase * (1 - phase);
    const safeX = Math.max(2, Math.min(trackWidth - diameter - 2, position));
    const center = safeX + diameter / 2;
    const maxWidth = 2 * Math.min(center - 2, trackWidth - center - 2);
    const width = Math.max(diameter, Math.min(diameter * (1 + amount), maxWidth));
    const area = Math.PI * diameter * diameter / 4;
    const corner = 1 - Math.PI / 4;
    const height = 2 * area / (width + Math.sqrt(width * width - 4 * corner * area));
    return {x: center - width / 2, width: width, height: height};
}
function target(trackWidth, diameter, checked, mirrored) {
    return checked !== mirrored ? trackWidth - diameter - 4 : 4;
}
