// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 420
    height: 780
    Shell.Config { id: config }
    Shell.TimerState { id: countdown; theme: config }
    Shell.MediaState { id: sharedMedia }
    QtObject { id: clock; property date date: new Date(2026, 11, 2, 18, 30) }
    QtObject {
        id: scene
        property var theme: config
        property var shellTimer: countdown
        property var shellMedia: sharedMedia
        property var clock: clock
        property var device: null
        property var liveVolume: null
        property var modules: []
        property var sessionActions: []
        property var notify: null
        property bool quiet: false
        property bool calendarOpen: false
        property bool captureReady: false
        property bool notificationBusy: false
        property string page: "controls"
        property var actions: []
        function openPage(name) { page = name; }
        function openNotifications() {}
        function showDockFromControls(keyboard) {}
        function captureScreen() {}
        function runAction(action, value) { actions = actions.concat([{action: action, value: value}]); }
    }
    QtObject { id: pipewire; property int percent: 30; property bool muted: false }
    Shell.Controls {
        id: controls
        width: 300
        height: 740
        stateModel: scene
    }
    TestCase {
        name: "ControlCenterActions"
        when: windowShown
        function init() {
            countdown.cancel();
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({focusMinutes: 40, breakMinutes: 7, animationsEnabled: false}));
            controls.height = 740;
            controls.width = 300;
            scene.calendarOpen = false;
            scene.modules = [];
            scene.page = "controls";
            scene.device = null;
            scene.liveVolume = null;
            pipewire.percent = 30;
            pipewire.muted = false;
            scene.actions = [];
            wait(20);
        }
        function cleanup() { countdown.cancel(); }
        function button(name) {
            const item = findChild(controls, name);
            verify(item !== null, name + " exists");
            verify(item.width >= 48 && item.height >= 48, name + " touch target");
            return item;
        }
        function activate(name) {
            const item = button(name);
            item.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            keyClick(Qt.Key_Space);
            return item;
        }
        function test_configured_focus_pause_resume_cancel() {
            activate("focusStart");
            compare(countdown.running, true);
            compare(countdown.focus, true);
            compare(countdown.total, 2400);
            compare(findChild(controls, "timerHeading").text, "집중 · 40:00", "same clock format as the island");
            compare(controls.clock(299), "04:59");
            compare(controls.clock(3723), "1:02:03");
            activate("timerPause");
            compare(countdown.paused, true);
            activate("timerPause");
            compare(countdown.running, true);
            activate("timerCancel");
            compare(countdown.active, false);
            compare(countdown.finished, false);
        }
        function test_completion_confirmation_and_configured_break() {
            countdown.startFocus(5);
            countdown.tick(countdown.endsAt);
            wait(20);
            verify(button("timerCancel").visible);
            activate("timerCancel");
            compare(countdown.finished, false);
            activate("breakStart");
            compare(countdown.running, true);
            compare(countdown.focus, false);
            compare(countdown.total, 420);
        }
        function test_flow_keeps_buttons_inside_narrow_sheet() {
            for (const state of ["idle", "running", "finished"]) {
                if (state === "running") countdown.startFocus(5);
                else if (state === "finished") countdown.tick(countdown.endsAt);
                wait(20);
                for (const name of ["focusStart", "breakStart", "timerPause", "timerCancel"]) {
                    const item = button(name);
                    if (!item.visible) continue;
                    const point = item.mapToItem(controls, 0, 0);
                    verify(point.x >= 0 && point.x + item.width <= controls.width + 1,
                           name + " fits the 300px sheet");
                }
            }
        }
        function test_keyboard_focus_scrolls_short_sheet_to_the_action() {
            controls.height = 100;
            countdown.startFocus(5);
            wait(20);
            const cancel = button("timerCancel");
            cancel.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            const point = cancel.mapToItem(controls, cancel.width / 2, cancel.height / 2);
            verify(point.y >= 0 && point.y <= controls.height, "focused timer action is scrolled into view");
            keyClick(Qt.Key_Space);
            compare(countdown.active, false);
        }
        function test_calendar_navigation_and_today_use_the_shared_component() {
            scene.calendarOpen = true;
            tryVerify(() => findChild(controls, "controlCalendar") !== null);
            const calendar = findChild(controls, "controlCalendar");
            compare(calendar.month, 11);
            activate("calendarNext");
            compare(calendar.month, 0);
            compare(calendar.year, 2027);
            activate("calendarToday");
            compare(calendar.month, 11);
            compare(calendar.selectedDate.getDate(), 2);
        }
        function test_tasks_can_open_when_desktop_widgets_are_disabled() {
            config.desktopWidget = false;
            activate("openTasks");
            compare(scene.page, "tasks");
        }
        function test_media_card_receives_the_screens_selected_player_state() {
            const loader = findChild(controls, "controlMediaLoader");
            tryVerify(() => loader !== null && loader.item !== null);
            compare(loader.item.media, sharedMedia);
        }
        function test_first_use_entry_opens_help_and_the_regular_entry_remains_available() {
            const welcome = findChild(controls, "beginnerWelcome");
            verify(welcome.visible);
            activate("beginnerOpenTips");
            compare(scene.page, "tips");
            config.tipsSeen = true;
            tryCompare(welcome, "visible", false);
            scene.page = "controls";
            activate("openTips");
            compare(scene.page, "tips", "help remains available after onboarding");
        }
        function test_system_settings_shortcuts_have_visible_names_and_fit_narrow_layouts() {
            scene.modules = ["kcm_kscreen", "kcm_networkmanagement", "kcm_pulseaudio", "kcm_bluetooth"];
            for (const width of [300, 240]) {
                controls.width = width;
                wait(30);
                for (const module of scene.modules) {
                    const item = button(module);
                    verify(item.visible);
                    verify(item.text.length > 0, "setting has a visible name, not only an icon");
                    verify(item.label.indexOf(item.text) >= 0, "spoken name matches the visible label");
                    const position = item.mapToItem(controls, 0, 0);
                    verify(position.x >= 0 && position.x + item.width <= controls.width + 1,
                           module + " fits the sheet");
                }
            }
            scene.modules = ["kcm_kscreen"];
            wait(20);
            verify(button("kcm_kscreen").visible);
            verify(!findChild(controls, "kcm_networkmanagement").visible,
                   "unavailable system modules are not offered");
        }
        function test_cards_follow_the_roundness_setting() {
            scene.device = {wifi: {enabled: true, name: "연결됨"}};
            scene.calendarOpen = true;
            for (const roundness of [8, 24, 40]) {
                config.applyOptions(config.normalized({surfaceRoundness: roundness, animationsEnabled: false}));
                wait(20);
                const wifi = button("wifiToggle").background;
                compare(wifi.radius, Math.min(roundness, wifi.height / 2), "toggle tile at " + roundness);
                const welcome = findChild(controls, "beginnerWelcome");
                compare(welcome.radius, Math.min(roundness, welcome.height / 2), "group at " + roundness);
                const timer = findChild(controls, "focusStart");
                let card = timer.parent;
                while (card && card.color === undefined) card = card.parent;
                compare(card.radius, Math.min(roundness, card.height / 2), "timer card at " + roundness);
                const calendar = findChild(controls, "controlCalendar").parent;
                compare(calendar.radius, Math.min(roundness, calendar.height / 2), "calendar at " + roundness);
            }
        }
        function test_toggle_focus_ring_survives_motion_changes_and_keyboard_activation() {
            config.applyOptions(config.normalized({animationsEnabled: true, motionDistance: 12,
                motionBase: "oneui", motionDessert: "mochi"}));
            scene.device = {wifi: {enabled: true, name: "연결됨"}};
            const wifi = button("wifiToggle");
            wifi.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            compare(wifi.background.border.width, 2);
            compare(wifi.background.border.color, config.berry);
            keyPress(Qt.Key_Space);
            config.setOption("reducedMotion", true);
            // This suite deliberately controls FileView completion: the new
            // preference becomes visible only after the real save handler runs.
            const store = findChild(config, "settingsStore");
            verify(store !== null);
            store.finishSave();
            compare(config.reducedMotion, true);
            compare(wifi.background.scale, 1);
            compare(wifi.background.border.width, 2);
            keyRelease(Qt.Key_Space);
            compare(scene.actions.length, 1);
            compare(scene.actions[0].action, "wifi");
        }
        function volumeActions() { return scene.actions.filter(item => item.action === "volume"); }
        // C11: hardware keys and output changes show in the open control center at once.
        function test_volume_follows_the_live_output() {
            scene.device = {sound: {value: 10, muted: false}};
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeBar");
            compare(bar.value, 30, "the live reading wins over the polled snapshot");
            pipewire.percent = 55;
            compare(bar.value, 55, "same turn, no poll");
            pipewire.muted = true;
            compare(findChild(controls, "muteToggle").on, true);
            scene.liveVolume = null;
            compare(bar.value, 10, "the snapshot remains the fallback");
        }
        // C10: readings of writes sent mid-drag must not pull the bar back after release.
        function test_released_level_ignores_stale_readings() {
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeBar");
            compare(bar.value, 30);
            const y = bar.height / 2;
            // A tap first: it never moves the level, and it settles the test
            // window's pointer state so the following touch reaches the bar.
            mouseClick(bar, 60, y);
            compare(bar.value, 30, "a tap does not change the level");
            const finger = touchEvent(bar);
            finger.press(0, bar, 60, y).commit();
            wait(20);
            for (let step = 1; step <= 10; ++step) {
                finger.move(0, bar, 60 + step * bar.width / 20, y).commit();
                wait(40);
            }
            finger.release(0, bar, 60 + bar.width / 2, y).commit();
            compare(bar.value, 80);
            verify(volumeActions().length >= 2, "levels were sent while dragging");
            compare(volumeActions()[volumeActions().length - 1].value, "80");
            const stale = Number(volumeActions()[0].value);
            verify(stale > 30 && stale < 80);
            pipewire.percent = stale;
            compare(bar.value, 80, "an older write's reading does not move the bar");
            pipewire.percent = 80;
            compare(bar.value, 80);
            pipewire.percent = 60;
            compare(bar.value, 60, "later changes, such as hardware keys, show again");
        }
        function test_failed_write_shows_the_actual_level_after_waiting() {
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeBar");
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(bar.value, 35);
            // The write fails: the device never reports 35.
            wait(1000);
            compare(bar.value, 35, "the bar waits for the device's answer");
            tryCompare(bar, "value", 30, 4000, "the device's own level returns when no echo arrives");
        }
        // C12: a vertical scroll that starts on the bar scrolls the sheet.
        function test_vertical_drag_on_the_bar_scrolls_instead_of_changing_volume() {
            controls.height = 220;
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeBar");
            let flick = bar;
            while (flick && flick.contentY === undefined) flick = flick.parent;
            verify(flick !== null);
            flick.contentY = 0;
            wait(20);
            verify(bar.mapToItem(controls, 0, 0).y + bar.height <= controls.height, "the bar starts in view");
            const y = bar.height / 2;
            mouseClick(bar, 100, y);
            const before = flick.contentY;
            const finger = touchEvent(bar);
            finger.press(0, bar, 100, y).commit();
            // A thumb starts diagonally before the scroll becomes clearly vertical.
            const path = [[9, -9], [12, -30], [14, -50], [16, -70], [18, -90]];
            for (const [dx, dy] of path) {
                finger.move(0, bar, 100 + dx, y + dy).commit();
                wait(20);
            }
            finger.release(0, bar, 118, y - 90).commit();
            wait(50);
            compare(bar.value, 30, "the level is unchanged");
            compare(volumeActions().length, 0);
            verify(flick.contentY > before, "the sheet scrolled");
        }
    }
}
