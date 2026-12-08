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

// The command belongs to the player, track and visible action at press time.
// Position ticks are intentionally not part of this snapshot.
function transportSnapshot(media, action, offset) {
    if (!media || !media.player) return null;
    // Player-level actions belong to the displayed player, not its song.
    // The next target and the current pin intent are part of the visible action.
    if (["cyclePlayer", "raisePlayer", "togglePlayerSelection"].includes(action)) {
        if (typeof media[action] !== "function") return null;
        const players = Array.isArray(media.players) ? media.players : [];
        if (!players.includes(media.player)) return null;
        let nextPlayer = null;
        if (action === "cyclePlayer") {
            if (players.length < 2) return null;
            nextPlayer = players[(players.indexOf(media.player) + 1) % players.length];
            if (!nextPlayer || nextPlayer === media.player) return null;
        }
        if (action === "raisePlayer" && media.canRaise !== true) return null;
        if (action === "togglePlayerSelection" && typeof media.pinned !== "boolean") return null;
        return {media, player: media.player, trackKey: "", action, playing: null, offset: 0,
            nextPlayer, pinned: action === "togglePlayerSelection" ? media.pinned : null};
    }
    if (typeof media.trackKey !== "string" || !media.trackKey) return null;
    const capability = action === "toggle" ? "canToggle" : action === "previous" ? "canPrevious"
        : action === "next" ? "canNext" : action === "seekBy" ? "canSeek" : "";
    if (!capability || media[capability] !== true || typeof media[action] !== "function") return null;
    if (action === "seekBy" && (!Number.isFinite(offset) || offset === 0)) return null;
    return {media, player: media.player, trackKey: media.trackKey, action,
        playing: action === "toggle" ? media.playing : null, offset: action === "seekBy" ? offset : 0};
}
function sameTransport(pressed, current) {
    return !!pressed && !!current && pressed.media === current.media && pressed.player === current.player
        && pressed.trackKey === current.trackKey && pressed.action === current.action
        && pressed.playing === current.playing && pressed.offset === current.offset
        && pressed.nextPlayer === current.nextPlayer && pressed.pinned === current.pinned;
}
function applyTransport(pressed, current) {
    if (!sameTransport(pressed, current)) return false;
    if (current.action === "seekBy") return current.media.seekBy(current.offset, current.trackKey) === true;
    return current.media[current.action]() !== false;
}

// Only explicit/recent choices own a player instance. The last-shown name
// is just an automatic fallback when no player is currently playing.
function selectedPlayer(players, preferred, recent, lastShown) {
    return (preferred && players.includes(preferred) ? preferred : null)
        || (recent && players.includes(recent) ? recent : null)
        || players.find(p => p.isPlaying)
        || players.find(p => p.dbusName === lastShown) || players[0] || null;
}
function hasNewPlayback(playing, recent, playingAtChoice) {
    if (!recent) return false;
    // Fast path for the usual handful of players; index larger snapshots once.
    if (playingAtChoice.length < 8)
        return playing.some(p => p !== recent && !playingAtChoice.includes(p));
    const previous = new Set(playingAtChoice);
    return playing.some(p => p !== recent && !previous.has(p));
}
