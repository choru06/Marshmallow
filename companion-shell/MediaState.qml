import QtQml
import Quickshell.Services.Mpris

// The player worth showing in the island. Loaded on its own, like the media card.
QtObject {
    readonly property var player: {
        const list = Mpris.players.values;
        return list.find(p => p.isPlaying) || null;
    }
    readonly property bool playing: player !== null
    readonly property string title: player ? (player.trackTitle || player.identity || "") : ""
    readonly property string artist: player ? (player.trackArtist || "") : ""
    function toggle() { if (player && player.canTogglePlaying) player.togglePlaying(); }
    function next() { if (player && player.canGoNext) player.next(); }
    function previous() { if (player && player.canGoPrevious) player.previous(); }
}
