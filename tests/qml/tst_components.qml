// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 480
    height: 640

    QtObject {
        id: theme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property bool isDark: false
        property bool motionEnabled: false
        property bool fades: false
        property real motionStrength: 1
        property real travel: 0
        property int radius: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return 0; }
    }
    QtObject {
        id: countdown
        property bool running: false
        property bool finished: false
        property bool focus: false
        property int remaining: 0
        function add(minutes) { remaining += minutes * 60; }
        function cancel() { running = false; remaining = 0; }
    }

    Column {
        spacing: 12
        width: 400
        Shell.Segmented {
            id: segmented
            theme: theme
            width: 400
            options: [["a", "하나"], ["b", "둘"], ["c", "셋"]]
            current: "a"
            onChosen: value => current = value
        }
        Shell.ListRow { id: toggleRow; theme: theme; width: 400; toggle: true; text: "스위치"; onClicked: current = !current }
        Shell.AdjustRow {
            id: adjust
            theme: theme
            width: 400
            title: "속도"
            keyName: "speed"
            value: 1
            minimum: 0.5
            maximum: 2
            increment: 0.25
            onSettled: amount => value = amount
        }
        // A setting whose write is refused (read-only settings file): value never changes.
        Shell.AdjustRow {
            id: refused
            theme: theme
            width: 400
            title: "둥글기"
            keyName: "refused"
            value: 16
            minimum: 8
            maximum: 40
            increment: 1
        }
        Shell.LevelBar { id: bar; theme: theme; width: 400; label: "음량"; symbol: "speaker"; level: 20 }
        Shell.TouchButton { id: button; theme: theme; text: "누르기" }
        Shell.Mascot { id: mascot; theme: theme }
        Shell.Island { id: island; theme: theme; timer: countdown }
    }
    SignalSpy { id: chosen; target: segmented; signalName: "chosen" }
    SignalSpy { id: settled; target: adjust; signalName: "settled" }
    SignalSpy { id: level; target: bar; signalName: "settled" }
    SignalSpy { id: pressed; target: button; signalName: "clicked" }

    TestCase {
        name: "ShellComponents"
        when: windowShown

        function test_segmented_picks_the_tapped_choice() {
            chosen.clear();
            mouseClick(segmented, segmented.width * 5 / 6, segmented.height / 2);
            compare(chosen.count, 1);
            compare(segmented.current, "c");
            compare(segmented.chosenIndex, 2);
            // Tapping the choice that is already selected reports nothing.
            mouseClick(segmented, segmented.width * 5 / 6, segmented.height / 2);
            compare(chosen.count, 1);
        }

        function test_toggle_row_switches() {
            compare(toggleRow.current, false);
            mouseClick(toggleRow);
            compare(toggleRow.current, true);
            verify(toggleRow.implicitHeight >= 48, "touch target");
        }

        function test_adjust_row_steps_within_its_range() {
            settled.clear();
            const slider = findChild(adjust, "speedSlider");
            verify(slider !== null);
            mouseClick(slider, slider.width - 2, slider.height / 2);
            verify(settled.count >= 1);
            compare(adjust.value, 2);
            mouseClick(slider, 2, slider.height / 2);
            compare(adjust.value, 0.5);
        }

        function test_adjust_row_returns_to_the_value_in_effect_after_a_refused_change() {
            const slider = findChild(refused, "refusedSlider");
            mouseClick(slider, slider.width - 2, slider.height / 2);
            tryCompare(slider, "value", 16, 1000, "the thumb does not claim a value that was not saved");
            slider.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            tryCompare(slider, "value", 16, 1000);
        }

        function test_level_bar_moves_by_drag_distance_only() {
            level.clear();
            mouseClick(bar, 8, 24);
            compare(Math.round(bar.value), 20, "a tap does not move the level");
            compare(level.count, 0);
            mousePress(bar, 80, 24);
            mouseMove(bar, 160, 24);
            mouseMove(bar, 280, 24);
            mouseRelease(bar, 280, 24);
            compare(Math.round(bar.value), 70);
            compare(level.signalArguments[level.count - 1][0], 70);
            bar.level = 40;
            compare(Math.round(bar.value), 40, "follows the reported level again after the drag");
            // The grip never sits on the label: it hides at a very low level.
            const grip = findChild(bar, "grip");
            verify(grip !== null);
            tryCompare(grip, "visible", true);
            bar.level = 1;
            tryCompare(grip, "visible", false);
            bar.level = 40;
        }

        function test_button_reports_clicks_only_when_enabled() {
            pressed.clear();
            mouseClick(button);
            compare(pressed.count, 1);
            button.enabled = false;
            mouseClick(button);
            compare(pressed.count, 1);
            button.enabled = true;
            verify(button.height >= 48 && button.width >= 48, "touch target");
        }

        function test_mascot_moods() {
            for (const mood of ["calm", "happy", "sleep"]) {
                mascot.mood = mood;
                compare(mascot.asleep, mood === "sleep");
            }
        }

        function test_island_appears_and_opens_for_a_timer() {
            compare(island.active, false);
            countdown.remaining = 300;
            countdown.running = true;
            compare(island.active, true);
            compare(island.clock(countdown.remaining), "05:00");
            const closedWidth = island.targetWidth;
            mouseClick(island.body);
            compare(island.expanded, true);
            tryVerify(() => island.targetWidth > closedWidth, 1000, "wider when open: " + island.targetWidth + " vs " + closedWidth);
            tryVerify(() => island.targetHeight > 32, 1000, "taller when open: " + island.targetHeight);
            countdown.cancel();
            compare(island.active, false);
            compare(island.expanded, false, "closes when nothing is left to show");
        }
    }
}
