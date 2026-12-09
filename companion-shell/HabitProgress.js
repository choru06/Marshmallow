// SPDX-License-Identifier: MIT
.pragma library

// Compare saved and proposed values without unbounded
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

// The number's elastic pop is budgeted before layout. At narrow widths
// move the controls to their own row instead of eliding significant digits.
function countColumns(width,numberWidth) {
    if (!Number.isFinite(width) || width<104) return 1;
    if (!Number.isFinite(numberWidth) || numberWidth<0) return 2;
    return width>=Math.ceil(numberWidth*1.12)+112 ? 3 : 2;
}
function popScale(value) {
    return Number.isFinite(value)?Math.max(1,Math.min(1.12,value)):1;
}

// A saved reading always uses the saved goal. If the proposed denominator
// differs, mark that transaction separately from a pure count increment.
function reading(savedCount,savedGoal,count,goal) {
    const goalChanged = goal !== savedGoal;
    const countChanged = count !== savedCount;
    return {confirmed:fraction(savedCount,savedGoal),proposed:fraction(count,goal),
        goalChanged:goalChanged,countChanged:countChanged,pending:goalChanged||countChanged,
        mark:goalChanged?"goal":countChanged?"count":"none"};
}
