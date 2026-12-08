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
