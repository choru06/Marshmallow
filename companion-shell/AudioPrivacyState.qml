// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQml
import Quickshell.Services.Pipewire
import "AudioPrivacyLogic.js" as Logic
import "MediaPrivacyLogic.js" as MediaLogic

// Optional, shared observer. No audio data, polling, process or permission
// changes: bind only the links and streams that could represent audio input capture.
QtObject {
    id: state
    readonly property bool ready: Pipewire.ready === true
    readonly property var candidates: ready ? Logic.inputLinks(Pipewire.links.values) : []
    readonly property int activeInputStreams: Logic.activeStreams(ready, candidates, PwLinkState.Active)
    readonly property bool active: activeInputStreams > 0
    readonly property PwObjectTracker tracker: PwObjectTracker {
        objects: state.candidates
    }
    // Which apps capture, for the top-bar indicator. Binding the capture
    // streams makes their application properties available.
    readonly property var apps: Logic.inputApps(candidates, PwLinkState.Active)
    readonly property PwObjectTracker streamTracker: PwObjectTracker {
        objects: Array.from(new Set(state.candidates.map(link => link.target)))
    }
    // A cheap hint for MediaPrivacyState: video links come and go with cameras and casts.
    readonly property int videoLinks: MediaLogic.videoLinkCount(ready, Pipewire.links.values)
}
