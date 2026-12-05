// SPDX-License-Identifier: MIT
.pragma library

// null means unsupported/unavailable, not "off". The actual MPRIS properties
// remain the source of truth; never synthesize a successful state change.
function shuffleValue(player) {
    return player && player.canControl === true && player.shuffleSupported === true
        && typeof player.shuffle === "boolean" ? player.shuffle : null;
}
function loopMode(player, modes) {
    if (!player || player.canControl !== true || player.loopSupported !== true) return null;
    for (const mode of ["none", "playlist", "track"])
        if (player.loopState === modes[mode]) return mode;
    return null;
}
function changeShuffle(player, expectedPlayer, observed) {
    if (!player || player !== expectedPlayer || typeof observed !== "boolean"
            || shuffleValue(player) !== observed) return false;
    player.shuffle = !observed;
    return true;
}
function changeLoop(player, expectedPlayer, observed, modes) {
    const current = loopMode(player, modes);
    if (!player || player !== expectedPlayer || current === null || current !== observed) return false;
    const next = current === "none" ? "playlist" : current === "playlist" ? "track" : "none";
    player.loopState = modes[next];
    return true;
}
