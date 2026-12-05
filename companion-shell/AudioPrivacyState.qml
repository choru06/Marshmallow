// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQml
import Quickshell.Services.Pipewire
import "AudioPrivacyLogic.js" as Logic

// Optional, shared observer. No audio data, polling, process or permission
// changes: bind only the links that could represent audio input capture.
QtObject {
    id: state
    readonly property bool ready: Pipewire.ready === true
    readonly property var candidates: ready ? Logic.inputLinks(Pipewire.links.values) : []
    readonly property int activeInputStreams: Logic.activeStreams(ready, candidates, PwLinkState.Active)
    readonly property bool active: activeInputStreams > 0
    readonly property PwObjectTracker tracker: PwObjectTracker {
        objects: state.candidates
    }
}
