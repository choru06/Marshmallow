// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "MediaPrivacyLogic.js" as Logic

// One shared observer for the top-bar privacy indicator. The microphone comes
// from the optional PipeWire capture observer (AudioPrivacyState); camera and
// screen sharing from one bounded daemon snapshot (`--helper media-privacy`),
// read only while it can matter: often while video is in use or flowing,
// rarely otherwise, never while the session is locked. Nothing is stopped,
// revoked or recorded here.
Scope {
    id: state
    // AudioPrivacyState, or null.
    property var audio: null
    // False while the session is locked or the shell is not watching.
    property bool allowed: true
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    readonly property bool videoSupported: daemon !== ""
    property var snapshot: null
    // Never asked again once the snapshot tool is missing.
    readonly property bool watching: allowed && videoSupported && !(snapshot && snapshot.reason === "pw-dump-missing")
    readonly property var microphoneApps: allowed && audio && audio.active === true && Array.isArray(audio.apps) ? audio.apps : []
    readonly property var cameraApps: watching && snapshot ? snapshot.camera : []
    readonly property var screenApps: watching && snapshot ? snapshot.screen : []
    readonly property bool videoActive: cameraApps.length > 0 || screenApps.length > 0
    readonly property var entries: Logic.entries(microphoneApps, cameraApps, screenApps)
    readonly property bool active: entries.length > 0
    readonly property string unknownNote: allowed ? Logic.unknownNote(videoSupported, snapshot) : ""
    // From the optional PipeWire observer; without it only the slow poll runs.
    readonly property int videoLinks: audio && typeof audio.videoLinks === "number" ? audio.videoLinks : 0
    readonly property int interval: Logic.pollInterval(watching, videoActive, videoLinks)

    // A video link that appears or goes away is read soon, not at the next tick.
    onVideoLinksChanged: if (watching) soon.restart()
    onWatchingChanged: if (!watching && !(snapshot && snapshot.reason === "pw-dump-missing")) snapshot = null

    function refresh() {
        if (!watching || request.running) return;
        request.start([daemon, "--helper", "media-privacy"]);
    }

    Timer {
        id: tick
        interval: Math.max(1000, state.interval)
        running: state.interval > 0
        repeat: true
        triggeredOnStart: true
        onTriggered: state.refresh()
    }
    Timer { id: soon; interval: 400; onTriggered: state.refresh() }
    BridgeProcess {
        id: request
        timeoutMs: 4000
        // A reply that lands after a lock is dropped, not shown on unlock.
        onFinished: result => state.snapshot = state.watching ? Logic.decodeSnapshot(result) : state.snapshot
    }
}
