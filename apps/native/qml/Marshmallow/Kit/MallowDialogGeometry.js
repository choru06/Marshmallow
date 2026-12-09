// SPDX-License-Identifier: MIT
.pragma library

function positive(value) { return Number.isFinite(value) ? Math.max(0, value) : 0; }
// Only the body may scroll. Keep the header, footer, modal frame and
// both action targets outside the scrolling viewport.
function bodyBudget(parentHeight, header, footer, padding, spacing, margin) {
    return Math.max(0, positive(parentHeight) - positive(header) - positive(footer)
        - 2 * positive(padding) - 2 * positive(spacing) - 2 * positive(margin));
}
function scrollTarget(origin, extent, viewport, current, command) {
    const low = Number.isFinite(origin) ? origin : 0;
    const high = low + Math.max(0, positive(extent) - positive(viewport));
    const page = Math.max(1, positive(viewport) - 24);
    let next = Number.isFinite(current) ? current : low;
    if (command === "home") next = low;
    else if (command === "end") next = high;
    else if (command === "up") next -= 32;
    else if (command === "down") next += 32;
    else if (command === "pageUp") next -= page;
    else if (command === "pageDown") next += page;
    return Math.max(low, Math.min(high, next));
}

// The end of an entrance animation must not replace a user-selected focus
// target. Root identity, not a label or object name, owns the decision.
function focusWithin(item, roots) {
    if (!item || !Array.isArray(roots)) return false;
    for (let node = item; node; node = node.parent) {
        if (node.visible === false || node.enabled === false) return false;
        if (roots.includes(node)) return true;
    }
    return false;
}
