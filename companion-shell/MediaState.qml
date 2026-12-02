import QtQml
import Quickshell.Services.Mpris

// Keep a paused player available so the island can resume it. A chosen player
// stays selected until it stops or disappears; another player can be picked explicitly.
QtObject {
    id: media
    property string preferredPlayer: ""
    property bool trackProgress: false
    readonly property var players: Mpris.players.values.filter(p => p &&
        (p.isPlaying || p.playbackState === MprisPlaybackState.Paused))
    readonly property var player: players.find(p => p.dbusName === preferredPlayer)
        || players.find(p => p.isPlaying) || players[0] || null
    readonly property bool present: player !== null
    readonly property bool playing: !!player && player.isPlaying
    readonly property bool paused: !!player && player.playbackState === MprisPlaybackState.Paused
    readonly property int playerCount: players.length
    readonly property string identity: player ? (player.identity || "미디어 플레이어") : ""
    readonly property string title: player ? (player.trackTitle || identity) : ""
    readonly property string artist: player ? (player.trackArtist || "") : ""
    readonly property bool canToggle: !!player && player.canTogglePlaying
    readonly property bool canNext: !!player && player.canGoNext
    readonly property bool canPrevious: !!player && player.canGoPrevious
    readonly property bool positionSupported: !!player && player.positionSupported
    readonly property real duration: !!player && player.lengthSupported && Number.isFinite(player.length)
        ? Math.max(0, player.length) : 0
    readonly property real position: !!player && player.positionSupported && Number.isFinite(player.position)
        ? Math.max(0, duration > 0 ? Math.min(duration, player.position) : player.position) : 0

    // MPRIS positions are interpolated on read. Refresh only while a visible
    // expanded island needs the progress bar, rather than polling while folded.
    property Timer progressClock: Timer {
        interval: 1000
        repeat: true
        running: media.trackProgress && media.playing && media.positionSupported
        onTriggered: if (media.player) media.player.positionChanged()
    }
    function rememberPlayer() {
        if (player) preferredPlayer = player.dbusName;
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
    function cyclePlayer() {
        if (players.length < 2) return;
        const index = players.indexOf(player);
        preferredPlayer = players[(index + 1) % players.length].dbusName;
    }
}
