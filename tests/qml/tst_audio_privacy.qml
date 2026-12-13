// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Services.Pipewire
import "../../companion-shell" as Shell

Item {
    id: root
    Shell.AudioPrivacyState { id: state }
    readonly property var mic: ({id: 1, isSink: false, isStream: false, audio: {muted: true}})
    readonly property var recorder: ({id: 2, isSink: true, isStream: true, audio: {}})
    readonly property var speaker: ({id: 3, isSink: true, isStream: false, audio: {}})
    QtObject { id: first; property var source: root.mic; property var target: root.recorder; property int state: PwLinkState.Paused }
    QtObject { id: second; property var source: root.mic; property var target: root.recorder; property int state: PwLinkState.Paused }
    QtObject { id: monitor; property var source: root.speaker; property var target: root.recorder; property int state: PwLinkState.Active }
    TestCase {
        name: "AudioPrivacy"
        function init() {
            Pipewire.ready = false;
            Pipewire.links = {values: []};
            first.state = PwLinkState.Paused;
            second.state = PwLinkState.Paused;
        }
        function cleanup() {
            Pipewire.ready = false;
            Pipewire.links = {values: []};
        }
        function test_active_paused_removed_and_reconnected() {
            Pipewire.links = {values: [first, second, monitor]};
            verify(!state.active);
            compare(state.tracker.objects.length, 0);
            Pipewire.ready = true;
            compare(state.tracker.objects.length, 2);
            // Both channels feed one capture stream, bound once for its app name.
            compare(state.streamTracker.objects.length, 1);
            verify(!state.active);
            compare(state.apps.length, 0);
            compare(state.videoLinks, 0, "audio links are not video");
            first.state = PwLinkState.Active;
            tryVerify(() => state.active);
            compare(state.apps.length, 1);
            compare(state.apps[0].app, null);
            second.state = PwLinkState.Active;
            compare(state.activeInputStreams, 1);
            first.state = PwLinkState.Paused;
            verify(state.active);
            second.state = PwLinkState.Paused;
            verify(!state.active);
            second.state = PwLinkState.Active;
            verify(state.active);
            Pipewire.links = {values: [monitor]};
            verify(!state.active);
            compare(state.tracker.objects.length, 0);
            Pipewire.links = {values: [second]};
            verify(state.active);
            Pipewire.ready = false;
            verify(!state.active);
            compare(state.tracker.objects.length, 0);
        }
    }
}
