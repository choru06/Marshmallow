// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 640
    height: 500

    QtObject {
        id: ambientTheme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property bool isDark: false
        property bool motionEnabled: true
        property bool reducedMotion: false
        property bool fades: true
        property real motionStrength: 1
        property real travel: 12
        property string motionBase: "house"
        property string motionDessert: "marshmallow"
        property var motionOverrides: ({})
        property int radius: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? ms : 0; }
    }
    QtObject {
        id: timerModel
        property bool running: false
        property bool paused: false
        property bool finished: false
        property bool focus: false
        property int remaining: 300
        function add(minutes) { remaining += minutes * 60; }
        function togglePause() { paused = !paused; running = !paused; }
        function cancel() { running = false; paused = false; remaining = 0; }
    }
    QtObject {
        id: mediaModel
        property bool playing: false
        property bool paused: false
        readonly property bool present: playing || paused
        property string title: "재생 중인 음악"
        property string artist: "연주자"
        function previous() {}
        function next() {}
        function toggle() { playing = !playing; paused = !playing; }
    }
    Component {
        id: mascotComponent
        Shell.Mascot { x: 24; y: 24; theme: ambientTheme }
    }
    Component {
        id: islandComponent
        Shell.Island { x: 100; y: 100; theme: ambientTheme; timer: timerModel; media: mediaModel }
    }
    TestCase {
        name: "AmbientMotion"
        when: windowShown

        function init() {
            ambientTheme.motionEnabled = true;
            ambientTheme.reducedMotion = false;
            ambientTheme.fades = true;
            ambientTheme.motionBase = "house";
            ambientTheme.motionDessert = "marshmallow";
            ambientTheme.motionOverrides = ({});
            ambientTheme.travel = 12;
            timerModel.running = false;
            timerModel.paused = false;
            timerModel.finished = false;
            timerModel.remaining = 300;
            mediaModel.playing = false;
            mediaModel.paused = false;
        }
        function make(component, properties) {
            const item = createTemporaryObject(component, root, properties || {});
            verify(item !== null);
            waitForRendering(item);
            return item;
        }
        function test_recipe_change_stops_a_celebration_at_rest() {
            const mascot = make(mascotComponent);
            mascot.cheer();
            verify(mascot.celebrating);
            wait(60);
            verify(mascot.cheerPhase !== 0);
            ambientTheme.motionDessert = "jelly";
            compare(mascot.celebrating, false);
            compare(mascot.cheerPhase, 0);
            compare(mascot.bodyScaleX, 1);
            compare(mascot.bodyScaleY, 1);
            wait(500);
            compare(mascot.cheerPhase, 0, "stopped groups cannot resume an old hop");
        }
        function test_sleep_breathing_stops_for_ambient_off_hidden_and_reduced_motion() {
            const mascot = make(mascotComponent, {mood: "sleep"});
            const breathing = findChild(mascot, "mascotBreathing");
            tryVerify(() => mascot.breathPhase > 0);
            ambientTheme.motionOverrides = ({ambientEnabled: false});
            compare(breathing.running, false);
            compare(mascot.breathPhase, 0);
            compare(mascot.bodyScaleY, 1);
            ambientTheme.motionOverrides = ({});
            tryCompare(breathing, "running", true);
            mascot.visible = false;
            compare(breathing.running, false);
            compare(mascot.breathPhase, 0);
            mascot.visible = true;
            tryCompare(breathing, "running", true);
            ambientTheme.reducedMotion = true;
            compare(breathing.running, false);
            compare(mascot.breathPhase, 0);
            wait(100);
            compare(mascot.bodyScaleY, 1);
        }
        function test_ambient_off_also_stops_blink_timer() {
            const mascot = make(mascotComponent);
            const blink = findChild(mascot, "mascotBlink");
            compare(blink.running, true);
            ambientTheme.motionOverrides = ({ambientEnabled: false});
            compare(blink.running, false);
            compare(mascot.blinking, false);
        }
        function test_equalizer_returns_to_static_bars_when_ambient_is_disabled() {
            mediaModel.playing = true;
            const island = make(islandComponent);
            const bar = findChild(island, "islandMediaBar-0");
            verify(bar !== null);
            tryVerify(() => bar.pulse > 0);
            ambientTheme.motionOverrides = ({ambientEnabled: false});
            compare(bar.animate, false);
            compare(bar.pulse, 0);
            const height = bar.height;
            wait(200);
            compare(bar.height, height);
            ambientTheme.motionOverrides = ({});
            tryVerify(() => bar.pulse > 0);
            island.visible = false;
            compare(bar.animate, false);
            compare(bar.pulse, 0);
        }
        function test_reduced_motion_settles_an_opening_island() {
            timerModel.running = true;
            const island = make(islandComponent);
            island.expanded = true;
            tryCompare(island, "morphing", true);
            ambientTheme.reducedMotion = true;
            compare(island.morphing, false);
            compare(island.displayWidth, island.targetWidth);
            compare(island.displayHeight, island.targetHeight);
            compare(island.displayScale, 1);
            compare(island.displayX, 0);
            compare(island.displayY, 0);
            wait(400);
            compare(island.displayWidth, island.targetWidth);
            compare(island.expanded, true);
        }
        function test_ambient_off_keeps_functional_island_morphing() {
            ambientTheme.motionOverrides = ({ambientEnabled: false});
            timerModel.running = true;
            const island = make(islandComponent);
            const closedWidth = island.targetWidth;
            island.expanded = true;
            tryCompare(island, "morphing", true);
            tryCompare(island, "displayWidth", island.targetWidth, 1000);
            verify(island.displayWidth > closedWidth);
        }
        function test_disabling_motion_during_exit_keeps_the_island_hidden() {
            timerModel.running = true;
            const island = make(islandComponent);
            tryCompare(island, "displayOpacity", 1);
            timerModel.cancel();
            ambientTheme.motionEnabled = false;
            compare(island.displayOpacity, 0);
            compare(island.expanded, false);
            wait(400);
            compare(island.displayOpacity, 0, "old fade and geometry groups remain stopped");
        }
        function test_island_dark_controls_keep_contrast_and_settle_a_held_press() {
            timerModel.running = true;
            const island = make(islandComponent);
            island.expanded = true;
            tryCompare(island, "displayWidth", island.targetWidth, 1000);
            const more = findChild(island, "islandAddMinute");
            verify(more.background.color.a < 0.5, "the dark island keeps its translucent button surface");
            ambientTheme.motionDessert = "jelly";
            verify(more.background.color.a < 0.5, "a recipe switch cannot replace the island palette");
            mousePress(more);
            try {
                tryVerify(() => more.background.pressure > 0);
                ambientTheme.reducedMotion = true;
                compare(more.background.pressure, 0);
                compare(more.background.contentOffset, 0);
                wait(150);
                compare(more.background.pressure, 0);
            } finally { mouseRelease(more); }
        }
        function test_large_island_bounds_the_strongest_spring_recipe() {
            ambientTheme.motionDessert = "jelly";
            ambientTheme.motionOverrides = ({curve: "spring", elasticity: 2, damping: 0, stretch: 2});
            timerModel.running = true;
            const island = make(islandComponent);
            const closedWidth = island.targetWidth;
            const closedHeight = island.targetHeight;
            island.expanded = true;
            const maximumWidth = Math.max(closedWidth, island.targetWidth) * 1.025;
            const maximumHeight = Math.max(closedHeight, island.targetHeight) * 1.025;
            for (let frame = 0; frame < 18; ++frame) {
                wait(30);
                verify(island.body.width <= maximumWidth + 1);
                verify(island.body.height <= maximumHeight + 1);
                verify(island.body.scale <= 1.035);
            }
        }
        function test_island_keyboard_controls_keep_large_touch_targets() {
            ambientTheme.motionEnabled = false;
            timerModel.running = true;
            const island = make(islandComponent);
            verify(island.body.height >= 48);
            findChild(island, "islandExpand").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(island.expanded, true);
            waitForRendering(island);
            const more = findChild(island, "islandAddMinute");
            const cancel = findChild(island, "islandTimerCancel");
            verify(more.width >= 48 && more.height >= 48);
            verify(cancel.width >= 48 && cancel.height >= 48);
            mouseClick(more);
            compare(timerModel.remaining, 360);
            mouseClick(cancel);
            compare(island.active, false);
        }
        function test_motion_changes_keep_pinned_paused_activities_and_feedback() {
            timerModel.running = true;
            mediaModel.playing = true;
            const island = make(islandComponent);
            island.expand();
            tryCompare(island, "displayWidth", island.targetWidth, 1000);
            island.pinned = true;
            timerModel.togglePause();
            mediaModel.toggle();
            island.level = 70;
            island.notice = "충전 중";
            ambientTheme.motionDessert = "pudding";
            wait(25);
            compare(island.expanded, true);
            compare(island.pinned, true);
            compare(island.hasTimer, true, "a paused timer survives motion changes");
            compare(island.hasMedia, true, "a paused player remains available");
            compare(island.activityCount, 2);
            compare(island.primaryKind, "volume");
            const bar = findChild(island, "islandMediaBar-0");
            compare(bar.animate, false);
            compare(bar.pulse, 0);
            ambientTheme.reducedMotion = true;
            compare(island.expanded, true);
            compare(island.pinned, true);
            compare(island.morphing, false);
            compare(island.displayWidth, island.targetWidth);
            island.collapse();
            compare(island.hasTimer, true);
            compare(island.hasMedia, true);
        }
    }
}
