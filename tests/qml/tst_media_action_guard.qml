// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtTest
import "../../companion-shell" as Shell

// MediaActionGuard sends a transport command only for the track and player
// state the finger pressed on, and sends it exactly once per activation.
Item {
    id: root
    width: 400
    height: 300

    QtObject {
        id: fakeMedia
        property var player: ({name: "player-a"})
        property string trackKey: "track-1"
        property bool canToggle: true
        property bool canNext: true
        property bool canPrevious: true
        property bool canSeek: true
        property bool playing: false
        property var otherPlayer: ({name: "player-b"})
        property var players: [player, otherPlayer]
        property bool pinned: false
        property bool canRaise: true
        function cyclePlayer() { calls = calls.concat(["cycle"]); }
        function raisePlayer() { calls = calls.concat(["raise"]); return true; }
        function togglePlayerSelection() { calls = calls.concat(["pin"]); return true; }
        property var calls: []
        property bool seekResult: true
        function toggle() { calls = calls.concat(["toggle"]); }
        function next() { calls = calls.concat(["next"]); }
        function previous() { calls = calls.concat(["previous"]); }
        function seekBy(offset, key) {
            calls = calls.concat(["seekBy:" + offset + ":" + key]);
            return seekResult;
        }
    }

    Button {
        id: button
        x: 20
        y: 20
        width: 120
        height: 56
        text: "재생"
        focusPolicy: Qt.StrongFocus
        Shell.MediaActionGuard {
            id: guard
            control: button
            media: fakeMedia
            transportCommand: "toggle"
        }
    }

    TestCase {
        name: "MediaActionGuard"
        when: windowShown

        function init() {
            fakeMedia.player = {name: "player-a"};
            fakeMedia.trackKey = "track-1";
            fakeMedia.canToggle = true;
            fakeMedia.canNext = true;
            fakeMedia.canPrevious = true;
            fakeMedia.canSeek = true;
            fakeMedia.playing = false;
            fakeMedia.pinned = false;
            fakeMedia.canRaise = true;
            fakeMedia.otherPlayer = {name: "player-b"};
            fakeMedia.calls = [];
            fakeMedia.seekResult = true;
            guard.transportCommand = "toggle";
            guard.seconds = 0;
            guard.media = fakeMedia;
            button.enabled = true;
            button.visible = true;
            guard.reset();
        }

        function test_reentrant_target_change_during_release_data() {
            return [{tag: "replacement", restore: false}, {tag: "a-b-a", restore: true}];
        }
        function test_reentrant_target_change_during_release(data) {
            mousePress(button);
            const observer = () => {
                if (guard.held) return;
                fakeMedia.trackKey = "track-2";
                compare(guard.currentSnapshot.trackKey, "track-2");
                if (data.restore) fakeMedia.trackKey = "track-1";
            };
            guard.heldChanged.connect(observer);
            try {
                mouseRelease(button);
                compare(fakeMedia.calls, []);
            } finally {
                guard.heldChanged.disconnect(observer);
            }
            mouseClick(button);
            compare(fakeMedia.calls, ["toggle"]);
        }

        function test_reentrant_click_during_release_sends_once() {
            mousePress(button);
            const observer = () => { if (!guard.held) button.clicked(); };
            guard.heldChanged.connect(observer);
            try {
                mouseRelease(button);
                compare(fakeMedia.calls, ["toggle"]);
            } finally {
                guard.heldChanged.disconnect(observer);
            }
        }

        function test_reentrant_new_press_owns_next_activation() {
            mousePress(button);
            let replaced = false;
            const observer = () => {
                if (guard.held || replaced) return;
                replaced = true;
                fakeMedia.trackKey = "track-2";
                guard.beginPress();
            };
            guard.heldChanged.connect(observer);
            try {
                mouseRelease(button);
                compare(fakeMedia.calls, []);
                verify(guard.held);
                compare(guard.pressedSnapshot.trackKey, "track-2");
            } finally {
                guard.heldChanged.disconnect(observer);
            }
            button.clicked();
            compare(fakeMedia.calls, ["toggle"]);
            verify(!guard.held);
        }

        function test_reentrant_cancel_during_release_revokes_activation() {
            mousePress(button);
            const observer = () => { if (!guard.held) guard.reset(); };
            guard.heldChanged.connect(observer);
            try {
                mouseRelease(button);
                compare(fakeMedia.calls, []);
            } finally {
                guard.heldChanged.disconnect(observer);
            }
            button.clicked();
            compare(fakeMedia.calls, ["toggle"]);
        }

        function test_reentrant_target_change_during_press_publication() {
            const observer = () => {
                if (!guard.pressedSnapshot) return;
                fakeMedia.trackKey = "track-2";
                compare(guard.currentSnapshot.trackKey, "track-2");
                fakeMedia.trackKey = "track-1";
            };
            guard.pressedSnapshotChanged.connect(observer);
            try {
                mousePress(button);
                verify(guard.invalidated);
                mouseRelease(button);
                compare(fakeMedia.calls, []);
            } finally {
                guard.pressedSnapshotChanged.disconnect(observer);
            }
            mouseClick(button);
            compare(fakeMedia.calls, ["toggle"]);
        }

        function test_mouse_click_sends_once() {
            mouseClick(button);
            compare(fakeMedia.calls, ["toggle"]);
            verify(!guard.held);
            verify(!guard.invalidated);
            compare(guard.pressedSnapshot, null);
        }

        function test_keyboard_space_sends_once() {
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(fakeMedia.calls, ["toggle"]);
            verify(button.activeFocus, "activating the button keeps keyboard focus on it");
        }

        function test_accessibility_click_without_press_uses_current_state() {
            button.clicked();
            compare(fakeMedia.calls, ["toggle"]);
            button.clicked();
            compare(fakeMedia.calls, ["toggle", "toggle"], "each activation sends one command");
        }

        function test_track_change_during_hold_drops_the_command() {
            mousePress(button);
            verify(guard.held);
            fakeMedia.trackKey = "track-2";
            verify(guard.invalidated);
            mouseRelease(button);
            compare(fakeMedia.calls, [], "the finger pressed on a different track");
            verify(!guard.held);
            mouseClick(button);
            compare(fakeMedia.calls, ["toggle"], "the next fresh press works again");
        }

        function test_track_returning_before_release_still_drops() {
            mousePress(button);
            fakeMedia.trackKey = "track-2";
            fakeMedia.trackKey = "track-1";
            mouseRelease(button);
            compare(fakeMedia.calls, [], "an A-B-A change is still a change");
        }

        function test_play_state_change_during_hold_drops_toggle() {
            mousePress(button);
            fakeMedia.playing = true;
            mouseRelease(button);
            compare(fakeMedia.calls, [], "another client already toggled playback");
        }

        function test_player_change_during_hold_drops() {
            mousePress(button);
            fakeMedia.player = {name: "player-b"};
            mouseRelease(button);
            compare(fakeMedia.calls, []);
        }

        function test_unrelated_capability_does_not_invalidate() {
            mousePress(button);
            fakeMedia.canNext = false;
            mouseRelease(button);
            compare(fakeMedia.calls, ["toggle"]);
        }

        function test_lost_capability_drops() {
            mousePress(button);
            fakeMedia.canToggle = false;
            mouseRelease(button);
            compare(fakeMedia.calls, []);
        }

        function test_hidden_during_hold_cancels_the_press() {
            mousePress(button);
            verify(guard.held);
            button.visible = false;
            verify(!guard.held, "hiding the button cancels its press");
            button.visible = true;
            mouseRelease(button);
            compare(fakeMedia.calls, [], "the abandoned press sends nothing");
            // A later assistive click uses fresh state and is not swallowed.
            button.clicked();
            compare(fakeMedia.calls, ["toggle"]);
        }

        function test_cancel_resets_the_hold() {
            mousePress(button);
            fakeMedia.trackKey = "track-2";
            verify(guard.invalidated);
            // Disabling the button takes the grab away and reports canceled().
            button.enabled = false;
            button.enabled = true;
            mouseRelease(button);
            verify(!guard.held);
            verify(!guard.invalidated);
            button.clicked();
            compare(fakeMedia.calls, ["toggle"], "an assistive click after a cancel is not swallowed");
        }

        function test_release_outside_does_not_send() {
            mousePress(button);
            mouseMove(root, 380, 280);
            mouseRelease(root, 380, 280);
            compare(fakeMedia.calls, []);
        }

        function test_release_outside_then_track_change_keeps_assistive_click() {
            mousePress(button);
            mouseMove(root, 380, 280);
            mouseRelease(root, 380, 280);
            fakeMedia.trackKey = "track-2";
            button.clicked();
            compare(fakeMedia.calls, ["toggle"],
                    "a stale hold from an abandoned press must not swallow the next activation");
        }

        function test_missing_media_and_track_do_nothing() {
            guard.media = null;
            mouseClick(button);
            button.clicked();
            guard.media = fakeMedia;
            fakeMedia.trackKey = "";
            mouseClick(button);
            compare(fakeMedia.calls, []);
        }

        function test_press_on_disabled_state_then_enable_drops() {
            fakeMedia.canToggle = false;
            mousePress(button);
            verify(guard.invalidated, "nothing was available when pressed");
            fakeMedia.canToggle = true;
            mouseRelease(button);
            compare(fakeMedia.calls, []);
        }

        function test_next_and_previous() {
            guard.transportCommand = "next";
            mouseClick(button);
            guard.transportCommand = "previous";
            mouseClick(button);
            compare(fakeMedia.calls, ["next", "previous"]);
        }

        function test_command_change_during_hold_drops() {
            mousePress(button);
            guard.transportCommand = "next";
            mouseRelease(button);
            compare(fakeMedia.calls, []);
        }

        function test_management_uses_player_not_track() {
            guard.transportCommand = "raisePlayer";
            mousePress(button);
            fakeMedia.trackKey = "track-2";
            verify(!guard.invalidated);
            mouseRelease(button);
            compare(fakeMedia.calls, ["raise"]);
        }
        function test_management_rejects_changed_next_or_pin_even_if_returned() {
            guard.transportCommand = "cyclePlayer";
            mousePress(button);
            const old = fakeMedia.otherPlayer;
            fakeMedia.otherPlayer = {name: "player-b"};
            fakeMedia.otherPlayer = old;
            verify(guard.invalidated);
            mouseRelease(button);
            compare(fakeMedia.calls, []);
            guard.transportCommand = "togglePlayerSelection";
            mousePress(button);
            fakeMedia.pinned = true;
            mouseRelease(button);
            compare(fakeMedia.calls, []);
            mouseClick(button);
            compare(fakeMedia.calls, ["pin"]);
        }
        function test_seek_boundaries_data() {
            return [
                {tag: "zero", seconds: 0, sent: false},
                {tag: "nan", seconds: NaN, sent: false},
                {tag: "infinite", seconds: Infinity, sent: false},
                {tag: "forward", seconds: 10, sent: true},
                {tag: "back", seconds: -10, sent: true}
            ];
        }
        function test_seek_boundaries(data) {
            guard.transportCommand = "seekBy";
            guard.seconds = data.seconds;
            mouseClick(button);
            compare(fakeMedia.calls, data.sent ? ["seekBy:" + data.seconds + ":track-1"] : []);
        }

        function test_seek_offset_change_during_hold_drops() {
            guard.transportCommand = "seekBy";
            guard.seconds = 10;
            mousePress(button);
            guard.seconds = -10;
            mouseRelease(button);
            compare(fakeMedia.calls, []);
        }
    }
}
