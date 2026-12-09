// SPDX-License-Identifier: MIT
.pragma library

function samePair(a, b) {
    return !!a && !!b && a.accent === b.accent && a.tint === b.tint;
}
function matchesSaved(pair, snapshot) {
    return !!pair && !!snapshot && snapshot.colorMode === "custom"
        && String(snapshot.customAccent).toUpperCase() === pair.accent
        && String(snapshot.customTint).toUpperCase() === pair.tint;
}

// An invalidated held action can never be redirected to a newer choice.
function canCommit(pressed, current, invalidated) {
    return !!current && !invalidated && (!pressed || samePair(pressed, current));
}

// Once a presentation or permission boundary is crossed, a pending
// interaction cannot acquire a new owner simply because eligibility returns.
function invalidate(previous, pending, eligible) {
    return previous === true || (pending === true && eligible !== true);
}
function presented(visible, enabled, windowVisible) {
    return visible === true && enabled === true && windowVisible === true;
}
