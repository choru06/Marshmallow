import QtQml
import Quickshell.Services.Pipewire

// Follows the default output so the island can show a change made with the hardware keys.
QtObject {
    readonly property var sink: Pipewire.defaultAudioSink
    readonly property bool ready: !!sink && !!sink.audio
    readonly property int percent: ready ? Math.round(sink.audio.volume * 100) : -1
    readonly property bool muted: ready && sink.audio.muted === true
    property PwObjectTracker tracker: PwObjectTracker { objects: [sink] }
}
