// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 390
    height: 120
    Shell.Config { id: config }
    Shell.BatteryStatus { id: battery; nativeEnabled: false }
    QtObject {
        id: scene
        property var theme: config
        property var batteryState: battery
        property var clock: ({date:new Date(2026, 11, 8, 18, 30)})
        property var targetScreen: root
        property var recordingTool: null
        property var device: null
        property var startupReveal: null
        property var notify: ({count:2})
        property int unreadNoteCount: 2
        property bool quiet: false
        property bool flatClock: false
        property int floatingChipInset: 0
        property bool audioInputActive: false
        property bool soundMuted: false
        property bool gesturesEnabled: false
        property bool refuseOpen: false
        property bool standaloneMode: false
        property color dockColor: config.card
        property string page: ""
        property string origin: ""
        property string focusedSetting: ""
        function openPage(name, from) {
            if (refuseOpen) return false;
            page = name;
            origin = from;
            return true;
        }
        function focusSetting(name) { focusedSetting = name; }
    }
    Shell.BatteryChipFixture { id: chip; anchors.fill: parent; scene: scene }

    TestCase {
        name: "BatteryChip"
        when: windowShown
        function reading(percent, plugged, state, seconds) {
            return {present:true, percent:percent, plugged:plugged, state:state, remainingSeconds:seconds};
        }
        function init() {
            config.appearanceMode = "light";
            config.highContrast = false;
            scene.flatClock = false;
            scene.refuseOpen = false;
            scene.standaloneMode = false;
            scene.page = "";
            scene.origin = "";
            scene.focusedSetting = "";
            battery.daemonReading = reading(80, false, "discharging", 600);
            verify(waitForPolish(chip.Window.window));
        }
        function pointIn(name) {
            const item = findChild(chip, name);
            verify(item && item.visible, name);
            return item.mapToItem(chip, item.width / 2, item.height / 2);
        }
        function click(name) {
            const pos = pointIn(name);
            mouseClick(chip, pos.x, pos.y);
        }
        function test_pointer_routes_battery_and_bell_without_changing_the_clock() {
            click("batterySegment");
            compare(scene.page, "controls");
            compare(scene.origin, "status");
            compare(scene.focusedSetting, "batteryInfoStatus");
            scene.focusedSetting = "";
            click("bellSegment");
            compare(scene.page, "notifications");
            compare(scene.focusedSetting, "");

            const status = findChild(chip, "statusButton");
            mouseClick(status, status.width - 12, status.height / 2);
            compare(scene.page, "controls");
            compare(scene.focusedSetting, "");
        }

        function test_standalone_battery_opens_the_detailed_settings() {
            scene.standaloneMode = true;
            click("batterySegment");
            tryCompare(scene, "page", "settings");
            compare(scene.focusedSetting, "batteryInfoStatus");
        }
        function test_disappearing_reading_falls_back_to_general_controls() {
            const pos = pointIn("batterySegment");
            mousePress(chip, pos.x, pos.y);
            battery.daemonReading = null;
            verify(!findChild(chip, "batterySegment").visible);
            mouseRelease(chip, pos.x, pos.y);
            compare(scene.page, "controls");
            compare(scene.focusedSetting, "");
        }
        function test_touch_on_battery_opens_details() {
            const pos = pointIn("batterySegment");
            const touch = touchEvent(chip);
            touch.press(0, chip, pos.x, pos.y).commit();
            touch.release(0, chip, pos.x, pos.y).commit();
            compare(scene.page, "controls");
            compare(scene.focusedSetting, "batteryInfoStatus");
        }

        function test_refused_open_cannot_queue_a_battery_focus() {
            scene.refuseOpen = true;
            click("batterySegment");
            compare(scene.page, "");
            compare(scene.focusedSetting, "");
        }
        function test_keyboard_keeps_general_controls_data() {
            return [{tag:"space", key:Qt.Key_Space}, {tag:"return", key:Qt.Key_Return},
                    {tag:"keypad-enter", key:Qt.Key_Enter}];
        }
        function test_keyboard_keeps_general_controls(data) {
            const status = findChild(chip, "statusButton");
            status.forceActiveFocus(Qt.TabFocusReason);
            keyClick(data.key);
            compare(scene.page, "controls");
            compare(scene.focusedSetting, "");
        }
        function test_gauge_geometry_theme_and_accessible_status() {
            const status = findChild(chip, "statusButton");
            const glyph = findChild(chip, "statusBatteryIndicator");
            verify(status.width >= 48 && status.height >= 48);
            verify(glyph !== null);
            const fill = findChild(glyph, "batteryLevelFill");
            const plug = findChild(glyph, "batteryPowerPlug");
            const outline = findChild(glyph, "batteryOutline");
            const warning = findChild(glyph, "batteryWarningMark");
            const critical = findChild(glyph, "batteryCriticalStroke");
            verify(warning && critical);

            compare(glyph.width, 26);
            compare(glyph.height, 18);
            compare(fill.width, 9.6);
            compare(fill.color, config.berry);
            compare(outline.border.width, 1);
            verify(!plug.visible);
            verify(warning.visible && !critical.visible);
            verify(status.Accessible.name.includes("배터리 80%, 배터리 부족, 약 10분 사용 가능"));
            battery.daemonReading = reading(50, false, "discharging", 180);
            compare(fill.width, 6);
            verify(warning.visible && critical.visible);
            verify(status.Accessible.name.includes("배터리 50%, 배터리 매우 부족, 약 3분 사용 가능"));

            const dayInk = String(config.ink);
            config.appearanceMode = "dark";
            config.highContrast = true;
            tryVerify(() => config.isDark);
            verify(dayInk !== String(config.ink));
            compare(outline.border.width, 2);
            battery.daemonReading = reading(50, true, "pending-charge", 60);
            compare(fill.width, 6);
            compare(fill.color, config.ink);
            verify(plug.visible);
            verify(!warning.visible && !critical.visible);
            verify(status.Accessible.name.includes("배터리 50%, 충전 대기"));
            verify(!status.Accessible.name.includes("1분"));
            battery.daemonReading = reading(100, true, "full");
            compare(fill.width, 12);
            compare(glyph.width, 26);
            compare(glyph.height, 18);
            battery.daemonReading = reading(0, false);
            compare(fill.width, 0);
            verify(glyph.visible);
            verify(!plug.visible);
            battery.daemonReading = reading(101, false);
            verify(!findChild(chip, "batterySegment").visible);
            verify(!status.Accessible.name.includes("배터리"));
        }
    }
}
