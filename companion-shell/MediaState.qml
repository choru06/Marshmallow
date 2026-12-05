import QtQml
import Quickshell.Services.Mpris
import "MediaQueueLogic.js" as Queue

// Which player the island and control center show, in this order:
// 1. preferredPlayer: picked explicitly (the swap button, selectPlayer). It stays
//    until that player stops or disappears, another one is picked, or auto mode is restored.
// 2. recentPlayer: the one just played, paused or skipped here, so the pause
//    button can be pressed again to resume. It gives way as soon as any other
//    player starts playing; using the controls never pins a player.
// 3. A playing player, then the one shown last, then any paused one.
QtObject {
    id: media
    property string preferredPlayer: ""
    property string recentPlayer: ""
    // Players already playing when recentPlayer was chosen. Only a player that
    // starts playing after that takes over.
    property var playingAtChoice: []
    property bool trackProgress: false
    // Every output's island and control center share this player choice.
    // Each one that shows the progress bar asks for it here.
    property var progressWatchers: []
    function watchProgress(owner, wanted) {
        const others = progressWatchers.filter(item => item !== owner);
        const next = wanted ? others.concat([owner]) : others;
        if (next.length !== progressWatchers.length) progressWatchers = next;
    }
    readonly property var players: Mpris.players.values.filter(p => p &&
        (p.isPlaying || p.playbackState === MprisPlaybackState.Paused))
    readonly property var playingNames: players.filter(p => p.isPlaying).map(p => p.dbusName)
    onPlayingNamesChanged: {
        const still = playingAtChoice.filter(name => playingNames.includes(name));
        if (recentPlayer !== "" && playingNames.some(name => name !== recentPlayer && !still.includes(name)))
            recentPlayer = "";
        if (still.length !== playingAtChoice.length) playingAtChoice = still;
    }
    onPlayersChanged: {
        const names = players.map(p => p.dbusName);
        if (preferredPlayer !== "" && !names.includes(preferredPlayer)) preferredPlayer = "";
        if (recentPlayer !== "" && !names.includes(recentPlayer)) recentPlayer = "";
    }
    readonly property bool pinned: preferredPlayer !== "" && players.some(p => p.dbusName === preferredPlayer)
    // Non-notifying holder so remembering the shown player inside onPlayerChanged
    // never creates a binding loop on `player`. Tests may still reset `lastShown`.
    readonly property var lastShownHolder: ({name: ""})
    property string lastShown: ""
    onLastShownChanged: lastShownHolder.name = lastShown
    readonly property var player: players.find(p => p.dbusName === preferredPlayer)
        || players.find(p => p.dbusName === recentPlayer)
        || players.find(p => p.isPlaying)
        || players.find(p => p.dbusName === lastShownHolder.name) || players[0] || null
    // 1-based position of the shown player, for "1/2" beside its name.
    readonly property int playerIndex: player ? players.indexOf(player) + 1 : 0
    readonly property string nextPlayerIdentity: players.length > 1 && player
        ? (players[(players.indexOf(player) + 1) % players.length].identity || "미디어 플레이어") : ""
    readonly property bool present: player !== null
    readonly property bool playing: !!player && player.isPlaying
    readonly property bool paused: !!player && player.playbackState === MprisPlaybackState.Paused
    readonly property int playerCount: players.length
    readonly property string identity: player ? (player.identity || "미디어 플레이어") : ""
    readonly property string title: player ? (player.trackTitle || identity) : ""
    readonly property string artist: player ? (player.trackArtist || "") : ""
    readonly property string album: player ? (player.trackAlbum || "") : ""
    readonly property string artworkUrl: player ? (player.trackArtUrl || "") : ""
    // A slider gesture belongs to one track and one player instance. The revision
    // also rejects an old gesture if a service restarts with the same D-Bus name.
    property int playerRevision: 0
    onPlayerChanged: {
        playerRevision += 1;
        if (player) lastShownHolder.name = player.dbusName;
    }
    readonly property string trackKey: player
        ? player.dbusName + ":" + player.uniqueId + ":" + playerRevision : ""
    readonly property bool canToggle: !!player && player.canTogglePlaying
    readonly property bool canNext: !!player && player.canGoNext
    readonly property bool canPrevious: !!player && player.canGoPrevious
    readonly property bool canSeek: !!player && player.canSeek === true
    readonly property bool canRaise: !!player && player.canRaise === true
    readonly property var loopModes: ({none: MprisLoopState.None, playlist: MprisLoopState.Playlist, track: MprisLoopState.Track})
    readonly property var shuffleValue: Queue.shuffleValue(player)
    readonly property var loopMode: Queue.loopMode(player, loopModes)
    function changeShuffle(expectedRevision, observed) {
        if (expectedRevision !== playerRevision) return false;
        return Queue.changeShuffle(player, player, observed);
    }
    function changeLoop(expectedRevision, observed) {
        if (expectedRevision !== playerRevision) return false;
        return Queue.changeLoop(player, player, observed, loopModes);
    }
    readonly property bool positionSupported: !!player && player.positionSupported
    readonly property real duration: !!player && player.lengthSupported && Number.isFinite(player.length)
        ? Math.max(0, player.length) : 0
    readonly property real position: !!player && player.positionSupported && Number.isFinite(player.position)
        ? Math.max(0, duration > 0 ? Math.min(duration, player.position) : player.position) : 0
    readonly property bool canSetPosition: canSeek && positionSupported && duration > 0

    // MPRIS positions are interpolated on read. Refresh only while an expanded
    // island or the control center needs the progress bar.
    property Timer progressClock: Timer {
        interval: 1000
        repeat: true
        // Opening controls should show the current position on the first frame,
        // without keeping an idle background timer running.
        triggeredOnStart: true
        running: (media.trackProgress || media.progressWatchers.length > 0) && media.playing && media.positionSupported
        onTriggered: if (media.player) media.player.positionChanged()
    }
    // Using a player's controls keeps it shown for now, without pinning it.
    function rememberPlayer() {
        if (!player || preferredPlayer === player.dbusName) return;
        recentPlayer = player.dbusName;
        playingAtChoice = playingNames.filter(name => name !== recentPlayer);
    }
    // An explicit choice, kept until that player goes away or the user changes mode.
    function selectPlayer(dbusName) {
        if (!players.some(p => p.dbusName === dbusName)) return false;
        preferredPlayer = dbusName;
        recentPlayer = "";
        playingAtChoice = [];
        return true;
    }
    // A picker row belongs to a player object, not just a reusable D-Bus name.
    function selectPlayerInstance(candidate) {
        if (!candidate || !players.includes(candidate)) return false;
        return selectPlayer(candidate.dbusName);
    }
    function releasePlayer() {
        if (!pinned) return false;
        // Clear the temporary selection before releasing the explicit one.
        // This reuses the existing automatic playing/last-shown priority.
        recentPlayer = "";
        playingAtChoice = [];
        preferredPlayer = "";
        return true;
    }
    function togglePlayerSelection() {
        if (pinned) return releasePlayer();
        return player ? selectPlayer(player.dbusName) : false;
    }
    function toggle() {
        if (!canToggle) return;
        rememberPlayer();
        player.togglePlaying();
    }
    function next() {
        if (!canNext) return;
        rememberPlayer();
        player.next();
    }
    function previous() {
        if (!canPrevious) return;
        rememberPlayer();
        player.previous();
    }
    function seekTo(seconds, expectedTrackKey) {
        if (!canSetPosition || !Number.isFinite(seconds)
            || (expectedTrackKey !== undefined && expectedTrackKey !== trackKey)) return false;
        const target = player;
        rememberPlayer();
        // Quickshell's MPRIS API uses seconds, including for writable position.
        target.position = Math.max(0, Math.min(duration, seconds));
        return true;
    }
    function seekBy(seconds, expectedTrackKey) {
        if (!canSeek || !Number.isFinite(seconds)
            || (expectedTrackKey !== undefined && expectedTrackKey !== trackKey)) return false;
        const target = player;
        // MPRIS interpolates on read; the UI binding may still be cached from
        // before the island or control center was opened (or the last tick).
        if (canSetPosition) {
            const livePosition = target.position;
            if (Number.isFinite(livePosition))
                return seekTo(Math.max(0, Math.min(duration, livePosition)) + seconds, expectedTrackKey);
        }
        // Live streams or unavailable positions can still support relative seeking.
        rememberPlayer();
        target.seek(seconds);
        return true;
    }
    function raisePlayer() {
        if (!canRaise) return false;
        player.raise();
        return true;
    }
    function cyclePlayer() {
        if (players.length < 2) return;
        const index = players.indexOf(player);
        selectPlayer(players[(index + 1) % players.length].dbusName);
    }
}
