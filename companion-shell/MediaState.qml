import QtQml
import Quickshell.Services.Mpris

// Keep a paused player available so the island can resume it. A chosen player
// stays selected until it stops or disappears; another player can be picked explicitly.
QtObject {
    id: media
    property string preferredPlayer: ""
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
    readonly property var player: players.find(p => p.dbusName === preferredPlayer)
        || players.find(p => p.isPlaying) || players[0] || null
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
    onPlayerChanged: playerRevision += 1
    readonly property string trackKey: player
        ? player.dbusName + ":" + player.uniqueId + ":" + playerRevision : ""
    readonly property bool canToggle: !!player && player.canTogglePlaying
    readonly property bool canNext: !!player && player.canGoNext
    readonly property bool canPrevious: !!player && player.canGoPrevious
    readonly property bool canSeek: !!player && player.canSeek === true
    readonly property bool canRaise: !!player && player.canRaise === true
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
        running: (media.trackProgress || media.progressWatchers.length > 0) && media.playing && media.positionSupported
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
        if (canSetPosition) return seekTo(position + seconds, expectedTrackKey);
        // Live streams can support relative seeking without exposing a timeline.
        const target = player;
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
        preferredPlayer = players[(index + 1) % players.length].dbusName;
    }
}
