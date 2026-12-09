// SPDX-License-Identifier: MIT
.pragma library

// Compare saved and proposed values using one denominator, with no unbounded
// geometry and no inferred save success. Saturated values remain saturated.
function fraction(count, goal) {
    if (!Number.isFinite(count) || !Number.isFinite(goal) || goal <= 0) return 0;
    return Math.max(0, Math.min(1, count / goal));
}

function span(width, confirmed, proposed, mirrored) {
    const w = Number.isFinite(width) ? Math.max(0, width) : 0;
    const a = fraction(confirmed, 1), b = fraction(proposed, 1);
    const start = Math.min(a,b), end = Math.max(a,b);
    const size = w * (end - start);
    return {x: w * (mirrored ? 1-end : start), width: size,
        direction: b > a ? 1 : b < a ? -1 : 0, markVisible: size >= 14};
}
