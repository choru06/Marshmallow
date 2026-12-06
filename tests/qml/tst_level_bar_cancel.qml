// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 480
    height: 300
    EverydayTheme { id: theme }
    Item {
        id: host
        anchors.fill: parent
        Shell.LevelBar {
            id: bar
            x: 20; y: 20; width: 400
            theme: theme
            label: "음량"
            symbol: "speaker"
            level: 30
        }
    }
    SignalSpy { id: writes; target: bar; signalName: "settled" }
    TestCase {
        name: "LevelBarCancellation"
        when: windowShown
        function init() {
            failOnWarning(/.*/);
            host.enabled = true;
            host.visible = true;
            bar.level = 30;
            bar.resetTarget();
            writes.clear();
        }
        function test_interrupted_track_press_data() {
            return [{tag: "disabled", property: "enabled"}, {tag: "hidden", property: "visible"}];
        }
        function test_interrupted_track_press(data) {
            mousePress(bar, 300, bar.height / 2);
            verify(bar.held);
            verify(bar.value > bar.level);
            compare(writes.count, 0);
            host[data.property] = false;
            tryCompare(bar, "held", false);
            compare(bar.value, 30);
            compare(writes.count, 0, "cancellation never commits the preview");
            host[data.property] = true;
            mouseRelease(bar, 300, bar.height / 2);
            wait(180);
            compare(writes.count, 0, "old release cannot commit");
            mouseClick(bar, 280, bar.height / 2);
            compare(writes.count, 1, "a fresh gesture works");
            compare(writes.signalArguments[0][0], 70);
        }
        function test_cancel_stops_drag_timer_but_keeps_already_sent_writes() {
            mousePress(bar, 240, bar.height / 2);
            mouseMove(bar, 280, bar.height / 2, 10);
            tryVerify(() => writes.count > 0, 1000);
            const count = writes.count;
            // The service has observed the earlier write; cancel must not
            // send either a final preview or a rollback command.
            bar.level = writes.signalArguments[count - 1][0];
            mouseMove(bar, 340, bar.height / 2, 10);
            bar.cancelGesture();
            compare(bar.held, false);
            compare(bar.value, bar.level);
            mouseRelease(bar, 340, bar.height / 2);
            wait(200);
            compare(writes.count, count);
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Left);
            compare(writes.count, count + 1);
        }
    }
}
