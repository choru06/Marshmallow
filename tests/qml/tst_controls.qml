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
        property var modules: []
        property var sessionActions: []
        property var notify: null
        property bool quiet: false
        property bool calendarOpen: false
        property bool captureReady: false
        property bool notificationBusy: false
        property string page: "controls"
        function openPage(name) { page = name; }
        function openNotifications() {}
        function showDockFromControls(keyboard) {}
        function captureScreen() {}
        function runAction(action, value) {}
    }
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
            config.applyOptions(config.normalized({focusMinutes: 40, breakMinutes: 7, animationsEnabled: false}));
            controls.height = 740;
            scene.calendarOpen = false;
            scene.page = "controls";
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
    }
}
