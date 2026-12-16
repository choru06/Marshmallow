// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtTest
import Quickshell
import Quickshell.Io
import "shell" as Shell

Item {
    id: root
    width: 420
    height: 780
    KoreanWrapFixture { id: koreanWrap }
    readonly property bool timerVisible: countdown.active || countdown.finished
    property var visibilityChanges: []
    onTimerVisibleChanged: visibilityChanges.push(timerVisible)

    QtObject {
        id: theme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color stroke: "#e1bbc3"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property bool isDark: false
        property bool motionEnabled: false
        property bool reducedMotion: false
        property var motionOverrides: ({})
        property bool fades: false
        property real motionStrength: 1
        property real travel: 0
        property int radius: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16, section: 24})
        property string graphicsQuality: "balanced"
        property bool shellNotifications: true
        property bool doNotDisturb: false
        property int focusMinutes: 25
        property int breakMinutes: 5
        property var widgetOrder: ["clock", "timer", "memo", "media"]
        property var widgetEnabled: ["clock", "timer"]
        property string widgetSize: "comfortable"
        property string widgetWidth: "standard"
        property string widgetSpacing: "normal"
        property int widgetColumnLimit: 0
        property string widgetFlow: "reading"
        property string widgetClockFormat: "24h"
        property bool widgetShowMascot: true
        property string calendarWeekStart: "system"
        property string memo: ""
        property var pinnedApps: []
        property string ddayTitle: "목표일"
        property string ddayDate: ""
        property string habitTitle: "물 마시기"
        property int habitCount: 0
        property int habitGoal: 8
        property int queuedHabitCount: -1
        property int queuedHabitGoal: -1
        property bool holdHabitWrites: false
        property bool settingsWritable: true
        property var queuedDdayDate: null
        property bool holdDdayWrites: false
        readonly property bool optionsSaving: queuedHabitCount >= 0 || queuedHabitGoal >= 0 || queuedDdayDate !== null
        function finishDdayWrite(ok) {
            const value = queuedDdayDate;
            if (ok) ddayDate = value;
            queuedDdayDate = null;
            if (ok) optionsSaved({ddayDate: value});
            else optionsSaveFailed();
        }
        property bool refuseHabitWrite: false
        signal optionsSaved(var snapshot)
        signal optionsSaveFailed()
        function finishHabitWrite(ok) {
            const value = queuedHabitCount;
            queuedHabitCount = -1;
            if (ok) {
                habitCount = value;
                optionsSaved({habitCount: value});
            } else optionsSaveFailed();
        }
        property bool desktopWidget: true
        property var widgetLayouts: ({})
        readonly property var editingOptions: ({
            desktopWidget: desktopWidget, widgetEnabled: widgetEnabled, widgetOrder: widgetOrder,
            widgetSize: widgetSize, widgetPosition: "top-left", widgetClockFormat: widgetClockFormat,
            widgetWidth: widgetWidth, widgetSpacing: widgetSpacing, widgetColumnLimit: widgetColumnLimit, widgetFlow: widgetFlow,
            widgetShowMascot: widgetShowMascot, calendarWeekStart: "system", tasksShowCompleted: false,
            focusMinutes: focusMinutes, breakMinutes: breakMinutes,
            ddayTitle: ddayTitle, ddayDate: queuedDdayDate === null ? ddayDate : queuedDdayDate, habitTitle: habitTitle, habitGoal: queuedHabitGoal >= 0 ? queuedHabitGoal : habitGoal,
            habitCount: queuedHabitCount >= 0 ? queuedHabitCount : habitCount
        })
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? ms : 0; }
        function widgetName(key) { return key; }
        function setOption(key, value) {
            if (key === "habitCount" && (!settingsWritable || refuseHabitWrite)) return false;
            if (key === "ddayDate" && holdDdayWrites) queuedDdayDate = value;
            else if (key === "habitCount" && holdHabitWrites) queuedHabitCount = value;
            else theme[key] = value;
            return true;
        }
    }
    Shell.TimerState { id: countdown; theme: theme }
    QtObject { id: clock; property date date: new Date(2026, 11, 2, 18, 30) }
    QtObject {
        id: scene
        property var theme: theme
        property var shellTimer: countdown
        property var clock: clock
        property color panelColor: theme.paper
        property string mood: "calm"
        property bool quiet: false
        property int noteCount: 0
        property string greeting: "좋은 저녁이에요"
        property bool calendarOpen: false
        property string openedPage: ""
        property string focusedSetting: ""
        function openCustomization(section, target) {
            openedPage = "appearance";
            focusedSetting = target || "";
        }
        property bool refuse: false
        property var device: null
        property var deviceState: null
        property var batteryState: null
        property var pinnedEntries: []
        property var launched: null
        property var newWindows: []
        function launchNewWindow(entry) { newWindows = newWindows.concat([entry.id]); }
        function openPage(page) { if (refuse) return false; openedPage = page; return true; }
        function launchPinned(row, source) { launched = row; }
    }
    QtObject { id: widgetPlayerA }
    QtObject { id: widgetPlayerB }
    QtObject {
        id: media
        property var player: widgetPlayerA
        property string trackKey: "track:1"
        property bool present: true
        property bool playing: true
        property string title: "오후의 음악"
        property string artist: "마시멜로"
        property bool canPrevious: true
        property bool canToggle: true
        property bool canNext: true
        property int toggles: 0
        property int previousCalls: 0
        property int nextCalls: 0
        function toggle() { playing = !playing; toggles += 1; }
        function previous() { previousCalls++; }
        function next() { nextCalls++; }
    }
    ScrollView {
        id: viewport
        width: 360
        height: 740
        clip: true
        contentWidth: availableWidth
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        Shell.WidgetBoard {
            id: board
            width: viewport.availableWidth
            shell: scene
            media: media
        }
    }
    // The desktop board: a fixed area between the top bar and the dock.
    Shell.WidgetBoard {
        id: fitBoard
        x: 2000
        visible: false
        shell: scene
        media: media
        width: implicitWidth
        fitWidth: 0
        fitHeight: 0
    }
    SignalSpy { id: completion; target: countdown; signalName: "completed" }
    Component { id: habitFixture; Shell.HabitWidget { width: 180 } }
    Component { id: widgetSettings; Shell.WidgetSettings { width: 350; z: 1 } }
    Component {
        id: systemFixture
        Shell.SystemWidget { width: 330; metrics: ({cpuPercent: 100,memPercent: 90}); battery: null }
    }

    TestCase {
        name: "CountdownState"
        when: windowShown
        function init() {
            countdown.cancel();
            theme.doNotDisturb = false;
            theme.shellNotifications = true;
            completion.clear();
        }
        function cleanup() { countdown.cancel(); }

        function test_invalid_start_preserves_existing_countdown() {
            verify(countdown.start(5));
            const deadline = countdown.endsAt;
            for (const minutes of [0, -1, 181, NaN, Infinity, "5", null]) {
                compare(countdown.start(minutes), false);
                compare(countdown.endsAt, deadline);
                compare(countdown.total, 300);
            }
        }
        function test_pause_add_resume_and_cancel() {
            countdown.start(1);
            countdown.endsAt = Date.now() + 12500;
            countdown.pause();
            compare(countdown.running, false);
            compare(countdown.paused, true);
            compare(countdown.remaining, 13);
            const saved = countdown.pausedMilliseconds;
            countdown.add(1);
            compare(countdown.total, 120);
            compare(countdown.remaining, 73);
            wait(30);
            compare(countdown.remaining, 73, "paused countdown does not spend time");
            countdown.resume();
            compare(countdown.running, true);
            compare(countdown.paused, false);
            verify(Math.abs(countdown.endsAt - Date.now() - saved - 60000) < 100);
            countdown.cancel();
            compare(countdown.active, false);
            compare(countdown.total, 0);
            compare(countdown.remaining, 0);
            compare(countdown.finished, false);
        }
        function test_completion_catches_up_once_and_stays_until_acknowledged() {
            countdown.start(5);
            countdown.tick(countdown.endsAt + 900000);
            compare(countdown.running, false);
            compare(countdown.finished, true);
            compare(countdown.remaining, 0);
            compare(countdown.progress, 1);
            compare(completion.count, 1);
            countdown.tick(Date.now() + 9999999);
            compare(completion.count, 1);
            compare(countdown.finished, true);
            countdown.cancel();
            compare(countdown.finished, false);
        }
        function test_focus_restores_only_the_quiet_mode_it_owned() {
            countdown.startFocus();
            compare(countdown.total, 1500);
            compare(theme.doNotDisturb, true);
            countdown.pause();
            compare(theme.doNotDisturb, true);
            countdown.startFocus(10);
            compare(theme.doNotDisturb, true);
            countdown.tick(countdown.endsAt);
            compare(theme.doNotDisturb, false);
            compare(countdown.lastWasFocus, true);
            compare(completion.signalArguments[0][0], true);
            theme.doNotDisturb = true;
            countdown.startFocus(5);
            countdown.cancel();
            compare(theme.doNotDisturb, true, "pre-existing quiet mode stays on");
            theme.doNotDisturb = false;
            countdown.startFocus(5);
            theme.doNotDisturb = false;
            countdown.cancel();
            compare(theme.doNotDisturb, false, "manual unmute is respected");
            countdown.startFocus(5);
            theme.shellNotifications = false;
            countdown.cancel();
            compare(theme.doNotDisturb, false, "switching notifier cannot leave an owned quiet preference behind");
        }
        function test_focus_replacement_and_break_release_quiet_mode() {
            countdown.startFocus(5);
            countdown.start(10);
            compare(countdown.focus, false);
            compare(theme.doNotDisturb, false);
            countdown.startFocus(5);
            countdown.startBreak();
            compare(countdown.total, 300);
            compare(countdown.focus, false);
            compare(theme.doNotDisturb, false);
        }
        function test_backwards_clock_adjustment_does_not_add_time() {
            countdown.start(1);
            const began = countdown.lastTickAt;
            countdown.tick(began + 10000);
            compare(countdown.remaining, 50);
            countdown.tick(began - 20000);
            compare(countdown.remaining, 50);
            countdown.tick(began + 30000);
            compare(countdown.finished, true);
        }
        function test_extension_is_bounded() {
            countdown.start(180);
            countdown.pause();
            countdown.add(1);
            compare(countdown.total, 10800);
            verify(countdown.progress >= 0 && countdown.progress <= 1);
        }
        function test_activity_stays_visible_during_completion_and_restart() {
            countdown.start(1);
            root.visibilityChanges = [];
            countdown.tick(countdown.endsAt);
            compare(root.visibilityChanges.length, 0, "completion does not temporarily hide an expanded island");
            countdown.start(5);
            compare(root.visibilityChanges.length, 0);
            countdown.pause();
            countdown.start(10);
            compare(root.visibilityChanges.length, 0, "replacing a paused countdown keeps its surface visible");
        }
    }
    TestCase {
        name: "WaveSixDesktopCards"
        when: windowShown
        readonly property var newIds: ["system", "shortcuts", "dday", "habit"]
        function init() {
            theme.widgetOrder = newIds;
            theme.widgetSize = "comfortable";
            theme.pinnedApps = [];
            theme.queuedDdayDate = null;
            theme.holdDdayWrites = false;
            theme.ddayDate = "";
            theme.ddayTitle = "목표일";
            theme.habitTitle = "물 마시기";
            theme.habitCount = 0;
            theme.habitGoal = 2;
            theme.queuedHabitCount = -1;
            theme.queuedHabitGoal = -1;
            theme.holdHabitWrites = false;
            theme.optionsSaved({habitCount: theme.habitCount});
            theme.settingsWritable = true;
            theme.refuseHabitWrite = false;
            scene.focusedSetting = "";
            scene.openedPage = "";
            scene.device = null;
            scene.deviceState = null;
            scene.batteryState = null;
            scene.pinnedEntries = [];
            scene.launched = null;
            scene.newWindows = [];
            clock.date = new Date(2026, 11, 2, 18, 30);
            viewport.contentItem.contentY = 0;
        }
        function showCards(ids) {
            theme.widgetEnabled = ids;
            tryCompare(board, "shownIds", ids);
            wait(20);
        }
        function test_system_updates_partial_metrics_and_opens_controls() {
            showCards(["system"]);
            const button = findChild(board, "widgetSystemControls");
            verify(button.label.includes("사용량 정보 없음"));
            verify(!button.label.includes("배터리"));
            scene.device = {powerProfile: "balanced"};
            scene.deviceState = {systemMetrics: {cpuPercent: null, memPercent: 42}};
            scene.batteryState = {present: true, percent: 78};
            compare(button.readings.join(), "배터리 78%,RAM 42%");
            compare(button.profile, "균형");
            scene.deviceState = {systemMetrics: {cpuPercent: 0, memPercent: 31}};
            compare(button.readings.join(), "배터리 78%,CPU 0%,RAM 31%");
            verify(button.height >= 48);
            mouseClick(button);
            compare(scene.openedPage, "controls");
        }
        function test_system_sparkline_reserves_stable_space_and_yields_to_large_text() {
            const widget=createTemporaryObject(systemFixture,root,{theme:theme});
            const flow=findChild(widget,"systemReadingsFlow");
            const cpu=findChild(widget,"systemMetric_cpu");
            const ram=findChild(widget,"systemMetric_memory");
            const spark=findChild(widget,"systemSparkline_cpu");
            const originalScale=theme.typeScale;
            try {
                wait(30);
                verify(cpu.graphWidth>0);
                verify(!spark.visible);
                const initial=[cpu.x,cpu.y,ram.x,ram.y,widget.implicitHeight];
                widget.recordSample({cpuPercent:100,memPercent:90},1000);
                widget.recordSample({cpuPercent:100,memPercent:90},4000);
                tryCompare(spark,"visible",true);
                wait(30);
                compare([cpu.x,cpu.y,ram.x,ram.y,widget.implicitHeight],initial);
                theme.typeScale={caption:22,control:32,body:32,section:36};
                widget.width=96;
                wait(30);
                compare(cpu.graphWidth,0);
                verify(!spark.visible);
                verify(cpu.width<=flow.width+0.001 && ram.width<=flow.width+0.001);
                verify(widget.label.includes("CPU 100%"));
                verify(widget.Accessible.description.includes("100%"));
                widget.width=400;
                tryVerify(()=>cpu.graphWidth>0 && spark.visible);
                theme.graphicsQuality="simple";
                compare(cpu.graphWidth,0);
                verify(!spark.visible);
                compare(widget.cpuHistory.length,2,"visual budget does not discard observation history");
            } finally {
                theme.graphicsQuality="balanced";
                theme.typeScale=originalScale;
            }
        }
        function test_system_sparkline_follows_actual_samples_and_resets_on_pause() {
            showCards(["system"]);
            const button = findChild(board, "widgetSystemControls");
            const reader = findChild(board, "widgetSystemMetrics");
            verify(reader !== null && reader.active);
            const height = button.height;
            button.resetHistory();
            const cpuCanvas = findChild(button, "systemSparkline_cpu");
            const ramCanvas = findChild(button, "systemSparkline_memory");
            verify(cpuCanvas && ramCanvas);
            scene.deviceState = {systemMetrics: {cpuPercent: 20, memPercent: 40}};
            compare(button.cpuHistory.length, 0, "fallback is a display value, not a timed sample");
            reader.sampled({cpuPercent: 20, memPercent: 40}, 1000);
            verify(!findChild(button, "systemSparkline_cpu").visible);
            reader.sampled({cpuPercent: 20, memPercent: 40}, 4000);
            compare(button.cpuHistory.join(","), "20,20", "unchanged samples still advance");
            tryVerify(() => findChild(button, "systemSparkline_cpu").visible);
            reader.sampled({cpuPercent: null, memPercent: 45}, 7000);
            compare(button.cpuHistory.length, 0, "unavailable CPU breaks only its own trend");
            compare(button.memoryHistory.join(","), "40,40,45");
            verify(!findChild(button, "systemSparkline_cpu").visible);
            reader.sampled({cpuPercent: 80, memPercent: 50}, 20000);
            compare(button.memoryHistory.join(","), "50", "long sampling gap breaks the trend");
            reader.sampled({cpuPercent: 70, memPercent: 50}, 23000);
            compare(button.cpuHistory.join(","), "80,70");
            compare(findChild(button, "systemSparkline_cpu"), cpuCanvas, "CPU canvas survives all samples");
            compare(findChild(button, "systemSparkline_memory"), ramCanvas, "RAM canvas survives all samples");
            compare(cpuCanvas.samples.join(","), "80,70");
            compare(cpuCanvas.parent.objectName, "systemMetric_cpu");
            compare(ramCanvas.parent.objectName, "systemMetric_memory");
            reader.sampled({cpuPercent: 75, memPercent: 50}, 24000);
            const points = cpuCanvas.points;
            compare(points.length, 3);
            fuzzyCompare(points[1].x - points[0].x, 3 * (points[2].x - points[1].x), 0.001);
            reader.sampled({cpuPercent: 70, memPercent: 50}, 24000);
            compare(cpuCanvas.points.length, 3);
            compare(ramCanvas.samples.join(","), "50,50,50");
            compare(button.Accessible.description, "CPU 관측 4초 최저 70%, 최고 80%, RAM 관측 4초 최저 50%, 최고 50%");
            board.presentationActive = false;
            verify(!reader.active);
            compare(button.cpuHistory.length, 0);
            compare(button.memoryHistory.length, 0);
            compare(button.Accessible.description, "");
            board.presentationActive = true;
            verify(reader.active);
            compare(findChild(button, "systemSparkline_cpu"), cpuCanvas, "pause does not recreate CPU canvas");
            compare(findChild(button, "systemSparkline_memory"), ramCanvas, "pause does not recreate RAM canvas");
            compare(button.height, height);
        }
        function test_system_reader_emits_even_when_display_value_is_unchanged() {
            showCards(["system"]);
            const button = findChild(board, "widgetSystemControls");
            const reader = findChild(board, "widgetSystemMetrics");
            const saved = TestFileStore.files;
            TestFileStore.files = Object.assign({}, saved, {
                "/proc/stat": "cpu 10 0 0 90",
                "/proc/meminfo": "MemTotal: 8192 kB\nMemAvailable: 4096 kB"
            });
            try {
                reader.previousCpu = null;
                button.resetHistory();
                reader.sample();
                const display = reader.value;
                wait(2); // distinct observation timestamp
                reader.sample();
                verify(reader.value === display, "display value stays deduplicated");
                compare(button.memoryHistory.join(","), "50,50");
            } finally {
                TestFileStore.files = saved;
                reader.previousCpu = null;
                reader.sample();
                button.resetHistory();
            }
        }
        function test_shortcuts_empty_state_and_single_tap_launch() {
            showCards(["shortcuts"]);
            mouseClick(findChild(board, "widgetShortcutsOpenApps"));
            compare(scene.openedPage, "apps");
            theme.pinnedApps = ["missing", "firefox", "FIREFOX", "org.kde.kate"];
            const card = findChild(board, "widget-shortcuts");
            const button = findChild(card, "widgetApp-firefox");
            const next = findChild(card, "widgetApp-org.kde.kate");
            verify(button && button.visible && button.width >= 48 && button.height >= 48);
            tryVerify(() => next.x >= button.x + button.width, 1000,
                      "pinned apps occupy distinct cells in the same row");
            compare(findChild(card, "widgetShortcutsOpenApps").visible, false);
            compare(findChild(card, "widgetApp-missing"), null);
            scene.pinnedEntries = [{entry: button.modelData, pinned: true, running: "firefox"}];
            mouseClick(button);
            compare(scene.launched.running, "firefox");
        }
        function test_shortcuts_short_touch_only_uses_the_ordinary_route() {
            theme.pinnedApps = ["firefox"];
            showCards(["shortcuts"]);
            const pin = findChild(board, "widgetApp-firefox");
            const p = pin.mapToItem(root, pin.width / 2, pin.height / 2);
            const tap = touchEvent(root);
            tap.press(0, root, p.x, p.y).commit();
            tap.release(0, root, p.x, p.y).commit();
            compare(scene.launched.entry.id, "firefox");
            compare(scene.newWindows, []);
        }
        function test_shortcuts_middle_click_requests_only_a_new_window() {
            theme.pinnedApps = ["firefox", "org.kde.kate"];
            showCards(["shortcuts"]);
            const pin = findChild(board, "widgetApp-firefox");
            scene.pinnedEntries = [{entry: pin.modelData, pinned: true, running: "firefox"}];
            mouseClick(pin, pin.width / 2, pin.height / 2, Qt.MiddleButton);
            compare(scene.launched, null);
            compare(scene.newWindows, ["firefox"]);
            mouseClick(pin);
            compare(scene.launched.running, "firefox");
            compare(scene.newWindows, ["firefox"]);
            scene.launched = null;
            const other = findChild(board, "widgetApp-org.kde.kate");
            mouseClick(other, other.width / 2, other.height / 2, Qt.MiddleButton);
            compare(scene.newWindows, ["firefox", "org.kde.kate"]);
            compare(scene.launched, null);
        }
        function test_shortcuts_middle_click_cancels_if_context_changes() {
            theme.pinnedApps = ["firefox", "org.kde.kate"];
            showCards(["shortcuts"]);
            const widget = findChild(board, "widgetShortcuts");
            const pin = findChild(widget, "widgetApp-firefox");
            const x = pin.width / 2, y = pin.height / 2;
            mousePress(pin, x, y, Qt.MiddleButton);
            widget.presentationActive = false;
            widget.presentationActive = true;
            mouseRelease(pin, x, y, Qt.MiddleButton);
            compare(scene.launched, null, "covered");
            compare(scene.newWindows, [], "a covered and restored surface cancels");
            mousePress(pin, x, y, Qt.MiddleButton);
            mouseMove(pin, -pin.width, y, 20, Qt.MiddleButton);
            mouseMove(pin, x, y, 20, Qt.MiddleButton);
            mouseRelease(pin, x, y, Qt.MiddleButton);
            compare(scene.launched, null, "drag");
            compare(scene.newWindows, [], "dragging away then returning cancels");
            pin.forceActiveFocus(Qt.TabFocusReason);
            mousePress(pin, x, y, Qt.MiddleButton);
            keyClick(Qt.Key_Right);
            tryVerify(() => findChild(widget, "widgetApp-org.kde.kate").activeFocus);
            mouseRelease(pin, x, y, Qt.MiddleButton);
            compare(scene.launched, null, "keyboard");
            compare(scene.newWindows, [], "keyboard navigation cancels");
            pin.forceActiveFocus(Qt.TabFocusReason);
            mousePress(pin, x, y, Qt.MiddleButton);
            keyClick(Qt.Key_Tab);
            tryVerify(() => !pin.activeFocus);
            mouseRelease(pin, x, y, Qt.MiddleButton);
            compare(scene.newWindows, [], "a focus handoff cancels");
            mousePress(pin, x, y, Qt.MiddleButton);
            theme.pinnedApps = ["firefox", "org.kde.dolphin"];
            tryVerify(() => !!findChild(widget, "widgetApp-org.kde.dolphin"));
            mouseRelease(pin, x, y, Qt.MiddleButton);
            compare(scene.launched, null, "replacement");
            compare(scene.newWindows, [], "a replacement page cancels even a retained pin");
            tryVerify(() => findChild(widget, "widgetApp-org.kde.dolphin").x >= pin.x + pin.width);
            mouseClick(pin, x, y, Qt.MiddleButton);
            compare(scene.newWindows, ["firefox"], "a fresh press still works");
        }
        function test_shortcuts_middle_click_rejects_replaced_entry_with_same_id() {
            const original = DesktopEntries.applications;
            theme.pinnedApps = ["firefox"];
            showCards(["shortcuts"]);
            const widget = findChild(board, "widgetShortcuts");
            const pin = findChild(widget, "widgetApp-firefox");
            const pos = pin.mapToItem(root, pin.width / 2, pin.height / 2);
            try {
                mousePress(root, pos.x, pos.y, Qt.MiddleButton);
                DesktopEntries.applications = {values: original.values.map(entry => entry.id === "firefox"
                    ? Object.assign({}, entry, {name: "Replacement"}) : entry)};
                tryVerify(() => findChild(widget, "widgetApp-firefox")?.label === "Replacement");
                mouseRelease(root, pos.x, pos.y, Qt.MiddleButton);
                compare(scene.newWindows, []);
                compare(scene.launched, null);
            } finally {
                DesktopEntries.applications = original;
            }
        }
        function test_shortcuts_pages_show_every_pin_without_growing_card() {
            failOnWarning(/Model size of .* is less than 0/);
            const original = DesktopEntries.applications;
            const entries = Array.from({length: 8}, (_, i) => ({
                id: "test-pinned-" + i, name: "Test App " + i, keywords: [], categories: []
            }));
            DesktopEntries.applications = ({values: original.values.concat(entries)});
            try {
                theme.pinnedApps = entries.map(entry => entry.id);
                showCards(["shortcuts"]);
                const card = findChild(board, "widget-shortcuts");
                const widget = findChild(card, "widgetShortcuts");
                const pager = findChild(card, "widgetShortcutsNextPage");
                tryVerify(() => pager.visible);
                compare(widget.pageCount, 2);
                compare(widget.entries.length, 5);
                wait(20);
                const height = card.implicitHeight;
                const position = pager.mapToItem(card, 0, 0);
                pager.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                tryCompare(widget, "page", 1);
                compare(widget.entries.map(entry => entry.id).join(","), entries.slice(5).map(entry => entry.id).join(","));
                tryCompare(card, "implicitHeight", height);
                tryVerify(() => {
                    const next = pager.mapToItem(card, 0, 0);
                    return Math.abs(next.x - position.x) < 1 && Math.abs(next.y - position.y) < 1;
                });
                verify(pager.activeFocus);
                const last = findChild(card, "widgetApp-test-pinned-7");
                verify(last && last.width >= 48 && last.height >= 48);
                last.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                compare(scene.launched.entry.id, "test-pinned-7");
                pager.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                compare(widget.page, 0);
                theme.widgetSize = "compact";
                tryCompare(widget, "pageCount", 3);
                const seen = [];
                for (let i = 0; i < 3; i++) {
                    seen.push(...widget.entries.map(entry => entry.id));
                    pager.click();
                }
                compare(seen.join(","), entries.map(entry => entry.id).join(","));
                compare(widget.page, 0);
                verify(pager.width >= 48 && pager.height >= 48);
                pager.click();
                pager.click();
                compare(widget.page, 2);
                theme.pinnedApps = [entries[0].id, entries[0].id, "missing", entries[1].id];
                tryCompare(widget, "page", 0);
                compare(widget.pageCount, 1);
                compare(widget.entries.length, 2);
                verify(!pager.visible);
            } finally {
                theme.pinnedApps = [];
                DesktopEntries.applications = original;
            }
        }
        function test_shortcuts_empty_state_explains_pinning() {
            showCards(["shortcuts"]);
            const card = findChild(board, "widget-shortcuts");
            const hint = findChild(card, "widgetShortcutsEmptyHint");
            const open = findChild(card, "widgetShortcutsOpenApps");
            verify(hint && hint.visible && hint.text.length > 0);
            compare(hint.font.family, theme.fontFamily);
            compare(hint.wrapMode, Text.Wrap);
            compare(open.Accessible.description, hint.text);
            verify(open.height >= 48);
            verify(hint.y + hint.height <= open.y, "the hint sits above the button");
            theme.pinnedApps = ["firefox"];
            tryCompare(hint, "visible", false);
            theme.pinnedApps = [];
            tryCompare(hint, "visible", true);
        }
        function test_shortcuts_arrow_keys_move_between_pins_across_pages() {
            const original = DesktopEntries.applications;
            const entries = Array.from({length: 8}, (_, i) => ({
                id: "key-pinned-" + i, name: "Key App " + i, keywords: [], categories: []
            }));
            DesktopEntries.applications = ({values: original.values.concat(entries)});
            try {
                theme.pinnedApps = entries.map(entry => entry.id);
                showCards(["shortcuts"]);
                const widget = findChild(board, "widgetShortcuts");
                const focused = () => {
                    const item = widget.Window.activeFocusItem;
                    return item && item.objectName.startsWith("widgetApp-") ? item.objectName.slice(10) : "";
                };
                tryCompare(widget, "pageCount", 2);
                findChild(widget, "widgetApp-key-pinned-0").forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Right);
                compare(focused(), "key-pinned-1");
                verify(widget.Window.activeFocusItem.visualFocus, "keyboard moves show the focus ring");
                keyClick(Qt.Key_Left);
                compare(focused(), "key-pinned-0");
                keyClick(Qt.Key_Left);
                compare(focused(), "key-pinned-0", "the first pin stays put");
                keyClick(Qt.Key_End);
                compare(widget.page, 1);
                compare(focused(), "key-pinned-7");
                keyClick(Qt.Key_Home);
                compare(widget.page, 0);
                compare(focused(), "key-pinned-0");
                for (let i = 0; i < 4; i++) keyClick(Qt.Key_Right);
                compare(focused(), "key-pinned-4");
                keyClick(Qt.Key_Right);
                compare(widget.page, 1, "stepping past the page edge turns the page");
                compare(focused(), "key-pinned-5");
                keyClick(Qt.Key_Left);
                compare(widget.page, 0);
                compare(focused(), "key-pinned-4");
                const columns = Math.min(findChild(widget, "widgetApp-key-pinned-0").parent.columns, widget.pageSize);
                findChild(widget, "widgetApp-key-pinned-0").forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Down);
                compare(focused(), "key-pinned-" + (columns < widget.pageSize ? columns : 5));
                keyClick(Qt.Key_Up);
                compare(focused(), "key-pinned-0");
                // Return still launches the focused pin after arrow moves, once.
                let launches = 0;
                const count = () => launches++;
                widget.launchRequested.connect(count);
                keyClick(Qt.Key_Right);
                keyClick(Qt.Key_Return);
                widget.launchRequested.disconnect(count);
                compare(launches, 1);
                compare(scene.launched.entry.id, "key-pinned-1");
                scene.launched = null;
                keyClick(Qt.Key_Right, Qt.ControlModifier);
                compare(focused(), "key-pinned-1", "modified arrows are left to the page");
            } finally {
                theme.pinnedApps = [];
                DesktopEntries.applications = original;
            }
        }
        function test_shortcuts_mirror_physical_arrows_and_reject_hidden_launch() {
            theme.pinnedApps = ["firefox", "org.kde.kate"];
            showCards(["shortcuts"]);
            const widget = findChild(board, "widgetShortcuts");
            const first = findChild(widget,"widgetApp-firefox");
            const second = findChild(widget,"widgetApp-org.kde.kate");
            verify(first && second);
            widget.LayoutMirroring.enabled = true;
            widget.LayoutMirroring.childrenInherit = true;
            tryCompare(widget,"mirroredGrid",true);
            first.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Left);
            tryCompare(second,"activeFocus",true);
            keyClick(Qt.Key_Right);
            tryCompare(first,"activeFocus",true);
            const entry = first.modelData;
            widget.visible = false;
            verify(!widget.launchEntry(entry,first));
            verify(!widget.launchEntry(entry,null));
            widget.visible = true;
            widget.LayoutMirroring.enabled = false;
            tryCompare(widget,"mirroredGrid",false);
        }
        function test_shortcuts_adaptive_page_preserves_focused_pin_and_covered_input() {
            const original = DesktopEntries.applications;
            const entries = Array.from({length: 8}, (_, i) => ({
                id: "anchor-pinned-" + i, name: "Anchor App " + i, keywords: [], categories: []
            }));
            DesktopEntries.applications = ({values: original.values.concat(entries)});
            try {
                theme.pinnedApps = entries.map(entry => entry.id);
                showCards(["shortcuts"]);
                const widget = findChild(board, "widgetShortcuts");
                const pin = findChild(widget, "widgetApp-anchor-pinned-4");
                verify(pin);
                pin.forceActiveFocus(Qt.TabFocusReason);
                theme.widgetSize = "compact";
                tryCompare(widget, "page", 1);
                const moved = findChild(widget, "widgetApp-anchor-pinned-4");
                verify(moved && moved.activeFocus);
                compare(moved, pin);
                theme.pinnedApps = [entries[4].id].concat(entries.filter(entry => entry.id !== entries[4].id).map(entry => entry.id));
                tryCompare(widget, "page", 0);
                verify(pin.activeFocus && findChild(widget,"widgetApp-anchor-pinned-4") === pin);
                const observed = pin.modelData;
                widget.presentationActive = false;
                verify(!widget.launchEntry(observed, pin));
                verify(!widget.launchEntry(observed, null));
                compare(scene.launched, null);
                widget.presentationActive = true;
                mousePress(pin);
                widget.presentationActive = false;
                widget.presentationActive = true;
                mouseRelease(pin);
                compare(scene.launched, null, "covered and restored pointer session remains invalid");
                mouseClick(pin);
                compare(scene.launched.entry.id, entries[4].id);
                const pager = findChild(widget,"widgetShortcutsNextPage");
                verify(pager && pager.visible);
                mousePress(pager);
                theme.pinnedApps = [entries[4].id,entries[1].id,entries[0].id]
                    .concat(entries.filter(entry => ![entries[4].id,entries[1].id,entries[0].id].includes(entry.id)).map(entry => entry.id));
                mouseRelease(pager);
                compare(widget.page,0,"an earlier pager press cannot navigate a replacement page");
                mouseClick(pager);
                compare(widget.page,1);
            } finally {
                theme.pinnedApps = [];
                DesktopEntries.applications = original;
            }
        }
        function test_shortcuts_reentrant_navigation_and_model_replacement() {
            const original = DesktopEntries.applications;
            const entries = Array.from({length: 12}, (_, i) => ({
                id: "handoff-pinned-" + i, name: "Handoff App " + i, keywords: [], categories: []
            }));
            DesktopEntries.applications = ({values: original.values.concat(entries)});
            try {
                theme.pinnedApps = entries.map(entry => entry.id);
                showCards(["shortcuts"]);
                const widget = findChild(board, "widgetShortcuts");
                tryCompare(widget, "pageCount", 3);
                let changed = false;
                const replace = () => {
                    if (changed) return;
                    changed = true;
                    widget.goToPage(0, "");
                    widget.goToPage(2, entries[11].id);
                    theme.pinnedApps = entries.slice().reverse().map(entry => entry.id);
                };
                widget.pageSnapshotChanged.connect(replace);
                try {
                    widget.goToPage(1, "");
                    tryCompare(widget, "page", 0);
                    const target = findChild(widget, "widgetApp-" + entries[11].id);
                    verify(target && target.activeFocus);
                    compare(widget.entries[0].id, entries[11].id);
                    compare(widget.requestedPage, widget.page);
                    verify(!widget.reconciling);
                } finally {
                    widget.pageSnapshotChanged.disconnect(replace);
                }
            } finally {
                theme.pinnedApps = [];
                DesktopEntries.applications = original;
            }
        }
        function test_shortcuts_pages_preserve_live_delegate_and_guard_removed_pin() {
            const original = DesktopEntries.applications;
            const entries = Array.from({length: 8}, (_, i) => ({
                id: "live-pinned-" + i, name: "Live App " + i, keywords: [], categories: []
            }));
            DesktopEntries.applications = ({values: original.values.concat(entries)});
            try {
                theme.pinnedApps = entries.map(entry => entry.id);
                showCards(["shortcuts"]);
                const widget = findChild(board, "widgetShortcuts");
                const button = findChild(widget, "widgetApp-live-pinned-1");
                button.forceActiveFocus(Qt.TabFocusReason);
                theme.pinnedApps = [entries[1].id, entries[0].id].concat(entries.slice(2).map(entry => entry.id));
                tryCompare(widget, "page", 0);
                compare(findChild(widget, "widgetApp-live-pinned-1"), button);
                verify(button.activeFocus);
                const old = button.modelData;
                theme.pinnedApps = theme.pinnedApps.filter(id => id !== old.id);
                verify(!widget.launchEntry(old, null));
                compare(scene.launched, null);
                const remaining = findChild(widget, "widgetApp-live-pinned-0");
                verify(remaining !== null);
                remaining.click();
                compare(scene.launched.entry.id, "live-pinned-0");
            } finally {
                theme.pinnedApps = [];
                DesktopEntries.applications = original;
            }
        }
        function test_dday_handles_today_past_future_and_unset_dates() {
            showCards(["dday"]);
            const button = findChild(board, "widgetDdayConfigure");
            const label = findChild(button, "widgetDdayReadout");
            compare(label.text, "");
            mouseClick(button);
            compare(scene.openedPage, "appearance");
            theme.ddayDate = "2026-12-03";
            compare(label.text, "D-1");
            clock.date = new Date(2026, 11, 3, 0, 0);
            compare(label.text, "D-Day");
            clock.date = new Date(2026, 11, 4, 0, 0);
            compare(label.text, "D+1");
            theme.ddayTitle = "수능";
            theme.ddayDate = "2026-12-24";
            compare(findChild(button, "widgetDdayDetail").text, "2026년 12월 24일 목요일 · 약 3주 남음");
            verify(button.label.startsWith("수능까지 20일 남았습니다"));
            theme.ddayDate = "2026-02-31";
            compare(label.text, "");
            compare(label.font.family, theme.fontFamily);
        }
        function test_habit_large_readout_and_pop_stay_in_layout_slot() {
            const original=theme.typeScale;
            const habit=createTemporaryObject(habitFixture,root,{theme:theme});
            verify(habit!==null);
            try {
                theme.typeScale={caption:26,control:28,body:30,section:48};
                theme.habitGoal=99; theme.habitCount=98;
                const count=findChild(habit,"widgetHabitCount"),slot=findChild(habit,"widgetHabitCountSlot");
                const plus=findChild(habit,"widgetHabitPlus"),minus=findChild(habit,"widgetHabitMinus");
                const achieved=findChild(habit,"widgetHabitAchieved");
                tryCompare(habit,"countColumns",2);
                wait(30);
                verify(plus.width>=48 && minus.width>=48);
                verify(plus.mapToItem(habit,0,0).y>=slot.mapToItem(habit,0,slot.height).y-0.001);
                plus.clicked();
                compare(count.text,"99 / 99");
                tryCompare(achieved,"visible",true);
                for (const raw of [1,1.12,1.5,0.5]) {
                    count.paintedScale=raw;
                    const left=count.mapToItem(slot,0,0);
                    const right=count.mapToItem(slot,count.width,count.height);
                    verify(left.x>=-0.001 && right.x<=slot.width+0.001);
                    verify(left.y>=-0.001 && right.y<=slot.height+0.001);
                }
                verify(!count.truncated);
                verify(count.Accessible.name.includes("99"));
                habit.width=400;
                tryCompare(habit,"countColumns",3);
                verify(plus.enabled===false && minus.enabled);
            } finally { theme.typeScale=original; }
        }
        function test_habit_counts_queued_taps_caps_progress_and_respects_bounds() {
            showCards(["habit"]);
            const card = findChild(board, "widget-habit");
            const plus = findChild(card, "widgetHabitPlus");
            const minus = findChild(card, "widgetHabitMinus");
            const achieved = findChild(card, "widgetHabitAchieved");
            const count = findChild(card, "widgetHabitCount");
            verify(plus.width >= 48 && plus.height >= 48);
            verify(minus.width >= 48 && minus.height >= 48);
            verify(!minus.enabled && !achieved.visible);
            theme.holdHabitWrites = true;
            mouseClick(plus);
            mouseClick(plus);
            compare(theme.habitCount, 0);
            compare(theme.queuedHabitCount, 2);
            compare(count.text, "2 / 2");
            verify(achieved.visible);
            compare(achieved.text, "목표 달성 · 저장 중");
            const solid = findChild(card, "widgetHabitConfirmedFill");
            const pending = findChild(card, "widgetHabitPendingFill");
            verify(solid !== null && pending !== null);
            compare(solid.width, 0);
            verify(pending.visible && pending.width > 0);
            mouseClick(plus);
            compare(card.item.implicitHeight > 0, true);
            compare(findChild(card, "widgetHabitProgress").Accessible.name, "습관 진행률 100%");
            mouseClick(minus);
            mouseClick(minus);
            compare(count.text, "1 / 2");
            verify(!achieved.visible);
            theme.queuedHabitCount = 99;
            verify(!plus.enabled);
        }
        function test_habit_pending_mark_distinguishes_add_and_remove_and_rollback() {
            theme.habitCount = 1;
            showCards(["habit"]);
            const card = findChild(board, "widget-habit");
            const plus = findChild(card, "widgetHabitPlus");
            const minus = findChild(card, "widgetHabitMinus");
            const pending = findChild(card, "widgetHabitPendingFill");
            const mark = findChild(card, "widgetHabitPendingMark");
            const increase = findChild(card, "widgetHabitPendingIncrease");
            const track = findChild(card, "widgetHabitProgress");
            verify(pending && mark && increase && track);
            verify(!pending.visible);
            theme.holdHabitWrites = true;
            plus.clicked();
            compare(pending.direction, 1);
            verify(pending.visible && mark.visible && increase.visible);
            verify(track.Accessible.description.includes("횟수 증가"));
            minus.clicked();
            compare(pending.direction, 0);
            verify(!pending.visible);
            minus.clicked();
            compare(pending.direction, -1);
            verify(pending.visible && mark.visible && !increase.visible);
            verify(track.Accessible.description.includes("횟수 감소"));
            theme.finishHabitWrite(false);
            compare(pending.direction, 0);
            verify(!pending.visible && !mark.visible);
            compare(theme.habitCount, 1);
        }
        function test_habit_goal_draft_preserves_saved_ratio_and_separate_mark() {
            theme.habitCount=4;
            theme.habitGoal=8;
            showCards(["habit"]);
            const card=findChild(board,"widget-habit");
            const track=findChild(card,"widgetHabitProgress");
            const solid=findChild(card,"widgetHabitConfirmedFill");
            const pending=findChild(card,"widgetHabitPendingFill");
            const countMark=findChild(card,"widgetHabitPendingMark");
            const goalMark=findChild(card,"widgetHabitPendingGoal");
            const status=findChild(card,"widgetHabitSaveStatus");
            verify(track && solid && pending && countMark && goalMark && status);
            theme.queuedHabitGoal=4;
            fuzzyCompare(solid.width/track.width,0.5,0.001);
            fuzzyCompare(pending.width/track.width,0.5,0.001);
            verify(goalMark.visible && !countMark.visible);
            compare(status.text,"목표 저장 중…");
            verify(track.Accessible.description.includes("목표 8"));
            verify(track.Accessible.description.includes("목표 4"));
            verify(track.Accessible.description.includes("목표 변경"));
            theme.queuedHabitCount=2;
            // Ratio is unchanged, but two values are still being saved.
            verify(!pending.visible);
            compare(status.text,"횟수와 목표 저장 중…");
            theme.queuedHabitCount=-1;
            theme.queuedHabitGoal=-1;
            tryCompare(status,"visible",false);
            verify(!pending.visible && !goalMark.visible);
            fuzzyCompare(solid.width/track.width,0.5,0.001);
        }
        function test_habit_count_save_feedback_and_retry() {
            showCards(["habit"]);
            const card = findChild(board, "widget-habit");
            const plus = findChild(card, "widgetHabitPlus");
            const minus = findChild(card, "widgetHabitMinus");
            const count = findChild(card, "widgetHabitCount");
            const status = findChild(card, "widgetHabitSaveStatus");
            verify(!status.visible);
            theme.holdHabitWrites = true;
            plus.clicked();
            plus.clicked();
            compare(count.text, "2 / 2");
            compare(status.text, "횟수 저장 중…");
            verify(plus.enabled && minus.enabled);
            // An older acknowledged snapshot must not clear the latest request.
            theme.habitCount = 1;
            theme.optionsSaved({habitCount: 1});
            compare(status.text, "횟수 저장 중…");
            theme.finishHabitWrite(false);
            compare(count.text, "1 / 2");
            verify(status.text.includes("저장하지 못했습니다"));
            plus.clicked();
            compare(status.text, "횟수 저장 중…");
            theme.finishHabitWrite(true);
            compare(count.text, "2 / 2");
            verify(!status.visible);
            compare(findChild(card, "widgetHabitAchieved").text, "✓ 목표 달성");
            verify(!findChild(card, "widgetHabitPendingFill").visible);
            // An unrelated failure cannot be presented as this card's failure.
            theme.optionsSaveFailed();
            verify(!status.visible);
            theme.refuseHabitWrite = true;
            minus.clicked();
            compare(count.text, "2 / 2");
            verify(status.text.includes("저장하지 못했습니다"));
            theme.refuseHabitWrite = false;
            theme.holdHabitWrites = false;
            minus.clicked();
            compare(count.text, "1 / 2");
            verify(!status.visible);
        }
        function test_habit_reset_shortcut_and_safe_confirmation() {
            theme.habitCount = 12;
            showCards(["habit"]);
            const button = findChild(board, "widgetHabitResetShortcut");
            verify(button.enabled && button.width >= 48 && button.height >= 48);
            mouseClick(button);
            compare(scene.openedPage, "appearance");
            compare(scene.focusedSetting, "widgetHabitReset");
            compare(theme.habitCount, 12, "opening the reset settings does not clear anything");
            const settings = createTemporaryObject(widgetSettings, root, {theme: theme});
            verify(settings !== null);
            const reset = findChild(settings, "widgetHabitReset");
            const bar = findChild(settings, "widgetHabitResetConfirmation");
            reset.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(bar.confirming);
            compare(bar.cancelButton.activeFocus, true, "default action is cancel");
            keyClick(Qt.Key_Return);
            compare(theme.habitCount, 12);
            compare(bar.confirming, false);
            compare(reset.activeFocus, true);
            keyClick(Qt.Key_Return);
            keyClick(Qt.Key_Escape);
            compare(bar.confirming, false);
            compare(theme.habitCount, 12);
            keyClick(Qt.Key_Return);
            verify(bar.confirming);
            bar.confirmButton.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(theme.habitCount, 0);
            compare(theme.habitTitle, "물 마시기");
            compare(theme.habitGoal, 2);
            compare(findChild(settings, "widgetHabitResetStatus").text, "횟수를 초기화했습니다.");
            compare(reset.enabled, false);
            compare(button.enabled, false);
            compare(findChild(settings, "widgetHabitGoal").activeFocus, true);
        }
        function test_habit_reset_rejects_stale_confirmation_and_can_retry_failure() {
            theme.habitCount = 9;
            showCards(["habit"]);
            const settings = createTemporaryObject(widgetSettings, root, {theme: theme});
            verify(settings !== null);
            const reset = findChild(settings, "widgetHabitReset");
            const bar = findChild(settings, "widgetHabitResetConfirmation");
            const status = findChild(settings, "widgetHabitResetStatus");
            reset.clicked();
            verify(bar.confirming);
            theme.habitCount = 10;
            compare(bar.confirming, false, "another screen changed the count");
            bar.accept();
            compare(theme.habitCount, 10);
            reset.clicked();
            theme.habitTitle = "걷기";
            compare(bar.confirming, false);
            reset.clicked();
            theme.habitGoal = 20;
            compare(bar.confirming, false);
            reset.clicked();
            theme.settingsWritable = false;
            compare(bar.confirming, false);
            compare(reset.enabled, false);
            theme.settingsWritable = true;
            theme.refuseHabitWrite = true;
            reset.clicked();
            bar.accept();
            compare(theme.habitCount, 10);
            verify(status.text.includes("저장하지 못했습니다"));
            theme.refuseHabitWrite = false;
            theme.holdHabitWrites = true;
            reset.clicked();
            bar.accept();
            compare(theme.habitCount, 10);
            compare(theme.queuedHabitCount, 0);
            compare(status.text, "저장 중…");
            theme.finishHabitWrite(false);
            compare(theme.habitCount, 10);
            verify(status.text.includes("저장하지 못했습니다"));
            reset.clicked();
            bar.accept();
            theme.finishHabitWrite(true);
            tryCompare(status, "text", "횟수를 초기화했습니다.");
            compare(theme.habitCount, 0);
            compare(theme.habitTitle, "걷기");
            compare(theme.habitGoal, 20);
        }
        function test_widget_option_draft_survives_failed_write_and_external_change() {
            theme.ddayDate = "2026-12-02";
            theme.holdDdayWrites = true;
            showCards(["dday"]);
            const settings = createTemporaryObject(widgetSettings, root, {theme: theme});
            verify(settings !== null);
            const date = findChild(settings, "widgetDdayDate");
            const status = findChild(settings, "widgetDdayDateWriteStatus");
            date.forceActiveFocus();
            date.selectAll();
            for (const key of "2028/2/29") keyClick(key);
            keyClick(Qt.Key_Return);
            verify(date.submitting && date.readOnly);
            compare(theme.queuedDdayDate, "2028-02-29");
            compare(date.text, "2028/2/29");
            compare(status.text, "저장 중…");
            theme.finishDdayWrite(false);
            tryVerify(() => !date.submitting);
            compare(theme.ddayDate, "2026-12-02");
            compare(date.text, "2028/2/29");
            verify(date.dirty && status.text.includes("저장하지 못했습니다"));
            date.forceActiveFocus();
            keyClick(Qt.Key_Return);
            verify(date.submitting);
            theme.finishDdayWrite(true);
            tryVerify(() => !date.dirty && !date.submitting);
            compare(date.text, "2028-02-29");
            verify(!status.visible);
            date.forceActiveFocus();
            date.selectAll();
            for (const key of "2030-01-01") keyClick(key);
            theme.ddayDate = "2029-12-31";
            verify(date.conflicted);
            keyClick(Qt.Key_Return);
            compare(theme.queuedDdayDate, null);
            compare(date.text, "2030-01-01");
            const reload = findChild(settings, "widgetDdayDateReload");
            verify(reload.visible && reload.width >= 48 && reload.height >= 48);
            reload.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(date.text, "2029-12-31");
            verify(date.activeFocus);
            verify(!date.dirty && !date.conflicted && !status.visible);
        }
        function test_widget_rejected_idle_draft_follows_external_change_but_failed_write_stays() {
            showCards(["dday"]);
            theme.ddayDate = "2028-02-29";
            const settings = createTemporaryObject(widgetSettings, root, {theme: theme});
            verify(settings !== null);
            const date = findChild(settings, "widgetDdayDate");
            const title = findChild(settings, "widgetDdayTitle");
            date.forceActiveFocus();
            date.selectAll();
            for (const key of "2027/2/29") keyClick(key);
            keyClick(Qt.Key_Return);
            verify(date.rejected);
            title.forceActiveFocus();
            theme.setOption("ddayDate", "2030-01-01");
            tryCompare(date, "text", "2030-01-01");
            verify(!date.dirty && !date.rejected);
            date.forceActiveFocus();
            date.selectAll();
            keyClick("2");
            theme.setOption("ddayDate", "2031-01-01");
            compare(date.text, "2");
            verify(date.conflicted);
            keyClick(Qt.Key_Escape);
            compare(date.text, "2031-01-01");

            theme.holdDdayWrites = true;
            date.selectAll();
            for (const key of "2032-02-29") keyClick(key);
            keyClick(Qt.Key_Return);
            verify(date.submitting);
            title.forceActiveFocus();
            theme.finishDdayWrite(false);
            tryVerify(() => !date.submitting && date.saveError !== "");
            theme.ddayDate = "2033-01-01";
            compare(date.text, "2032-02-29");
            verify(date.dirty && date.conflicted);
            date.forceActiveFocus();
            keyClick(Qt.Key_Escape);
            compare(date.text, "2033-01-01");
            verify(!date.dirty && !date.conflicted);
        }
        function test_settings_show_inline_fields_and_save_valid_values() {
            showCards(["dday", "habit"]);
            const settings = createTemporaryObject(widgetSettings, root, {theme: theme});
            verify(settings !== null);
            const date = findChild(settings, "widgetDdayDate");
            const goal = findChild(settings, "widgetHabitGoal");
            verify(date.visible && goal.visible);
            date.forceActiveFocus();
            for (const key of "2028/2/29") keyClick(key);
            keyClick(Qt.Key_Return);
            compare(theme.ddayDate, "2028-02-29");
            date.selectAll();
            for (const key of "2027/2/29") keyClick(key);
            keyClick(Qt.Key_Return);
            compare(theme.ddayDate, "2028-02-29");
            verify(date.rejected);
            goal.forceActiveFocus();
            goal.selectAll();
            keyClick("1");
            keyClick("2");
            keyClick(Qt.Key_Return);
            compare(theme.habitGoal, 12);
            goal.selectAll();
            keyClick("0");
            keyClick(Qt.Key_Return);
            compare(theme.habitGoal, 12);
            verify(goal.rejected);
            showCards(["habit"]);
            compare(findChild(settings, "widgetDdayDate"), null);
        }
        function test_widget_settings_preserve_failed_editor_on_reorder() {
            theme.ddayDate = "2026-12-02";
            theme.holdDdayWrites = true;
            showCards(["dday","habit"]);
            const settings = createTemporaryObject(widgetSettings, root, {theme: theme});
            const date = findChild(settings,"widgetDdayDate");
            verify(date !== null);
            date.forceActiveFocus();
            date.selectAll();
            for (const key of "2028/2/29") keyClick(key);
            keyClick(Qt.Key_Return);
            verify(date.submitting);
            theme.finishDdayWrite(false);
            tryVerify(() => !date.submitting && date.dirty);
            theme.widgetOrder = ["dday"].concat(theme.widgetOrder.filter(id => id !== "dday"));
            wait(20);
            compare(findChild(settings,"widgetDdayDate"),date);
            compare(date.text,"2028/2/29");
            verify(date.dirty && date.saveError !== "");
            date.forceActiveFocus();
            keyClick(Qt.Key_Return);
            verify(date.submitting);
            theme.finishDdayWrite(true);
            tryCompare(date,"dirty",false);
            compare(theme.ddayDate,"2028-02-29");
        }
        function test_settings_drop_rejected_draft_when_value_changes_elsewhere() {
            showCards(["dday"]);
            theme.ddayDate = "2028-02-29";
            const settings = createTemporaryObject(widgetSettings, root, {theme: theme});
            const date = findChild(settings, "widgetDdayDate");
            const title = findChild(settings, "widgetDdayTitle");
            date.forceActiveFocus();
            date.selectAll();
            for (const key of "2027/2/29") keyClick(key);
            keyClick(Qt.Key_Return);
            verify(date.rejected);
            title.forceActiveFocus();
            // Undo, import or a preset restores another date while the draft is idle.
            theme.setOption("ddayDate", "2030-01-01");
            tryCompare(date, "text", "2030-01-01");
            compare(date.rejected, false);
            // A draft being typed is never overwritten.
            date.forceActiveFocus();
            date.selectAll();
            keyClick("2");
            theme.setOption("ddayDate", "2031-01-01");
            compare(date.text, "2");
        }
        function test_dday_emphasizes_only_the_day_itself_and_wraps_long_titles() {
            showCards(["dday"]);
            const button = findChild(board, "widgetDdayConfigure");
            const label = findChild(button, "widgetDdayReadout");
            const title = findChild(button, "widgetDdayTitle");
            compare(button.accent, false);
            // Year end and a leap day, crossed by the shared clock at midnight.
            theme.ddayDate = "2027-01-01";
            clock.date = new Date(2026, 11, 31, 23, 59, 59);
            compare(label.text, "D-1");
            compare(button.accent, false);
            clock.date = new Date(2027, 0, 1, 0, 0, 0);
            compare(label.text, "D-Day");
            compare(button.accent, true);
            verify(button.background.selected);
            clock.date = new Date(2027, 0, 2, 0, 0, 0);
            compare(button.accent, false);
            theme.ddayDate = "2028-02-29";
            clock.date = new Date(2028, 1, 28, 23, 59, 59);
            compare(label.text, "D-1");
            clock.date = new Date(2028, 1, 29, 0, 0, 0);
            compare(button.accent, true);
            clock.date = new Date(2028, 2, 1, 0, 0, 0);
            compare(label.text, "D+1");
            compare(button.accent, false);
            // Use a realistic narrow card and the shipped Korean font, not
            // the arbitrary system fallback. Keep the 40-character limit.
            tryVerify(() => koreanWrap.ready, 5000, "bundled Korean font must load");
            const oldFont = theme.fontFamily;
            const oldWidth = viewport.width;
            try {
                theme.fontFamily = koreanWrap.family;
                viewport.width = 300;
                tryVerify(() => title.width > 0 && title.font.family === koreanWrap.family);
                wait(20);
                compare(title.lineCount, 1);
                const short = button.height;
                theme.ddayTitle = koreanWrap.twoLineSample(title.font, title.width);
                tryCompare(title, "lineCount", 2);
                verify(koreanWrap.advance(title.font, title.text) > title.width, "fixture requires wrapping");
                compare(title.truncated, false);
                theme.ddayTitle = "대학수학능력시험과졸업여행준비가족모임".repeat(3).slice(0, 40);
                tryCompare(title, "truncated", true);
                verify(koreanWrap.advance(title.font, title.text) > 2 * title.width, "fixture requires elision");
                compare(title.lineCount, 2);
                tryVerify(() => button.height > short);
                verify(title.mapToItem(button, title.width, 0).x <= label.mapToItem(button, 0, 0).x);
                compare(label.text, "D+1");
                compare(label.truncated, false);
                compare(title.font.family, theme.fontFamily);
                verify(button.Accessible.name.includes(theme.ddayTitle));
                verify(button.height >= 48);
            } finally {
                theme.ddayTitle = "목표일";
                viewport.width = oldWidth;
                theme.fontFamily = oldFont;
                wait(20);
            }
        }
    }
    TestCase {
        name: "DesktopWidgetBoard"
        when: windowShown
        function init() {
            countdown.cancel();
            theme.motionEnabled = false;
            theme.reducedMotion = false;
            theme.travel = 0;
            theme.motionOverrides = {};
            theme.widgetOrder = ["clock", "timer", "memo", "media"];
            theme.widgetEnabled = ["clock", "timer"];
            theme.widgetSize = "comfortable";
            theme.widgetClockFormat = "24h";
            theme.widgetShowMascot = true;
            theme.memo = "";
            scene.openedPage = "";
            media.present = true;
            media.playing = true;
            media.canToggle = true;
            media.canPrevious = true;
            media.canNext = true;
            media.player = widgetPlayerA;
            media.trackKey = "track:1";
            media.toggles = 0;
            media.previousCalls = 0;
            media.nextCalls = 0;
            viewport.width = 360;
            viewport.height = 740;
            viewport.contentItem.contentY = 0;
            wait(20);
        }
        function cleanup() { countdown.cancel(); }

        function test_widget_reflow_keeps_instance_and_settles_on_motion_disable() {
            theme.motionEnabled = true;
            theme.travel = 12;
            theme.motionOverrides = {ambientFactor: 2};
            theme.widgetEnabled = ["clock", "timer", "memo"];
            wait(100);
            const timer = findChild(board, "widget-timer");
            const previous = timer.y;
            theme.widgetOrder = ["timer", "clock", "memo", "media"];
            tryCompare(timer, "y", 0);
            compare(findChild(board, "widget-timer"), timer);
            verify(timer.reflowing);
            verify(timer.offsetY > 0 && timer.offsetY <= previous + 1);
            tryVerify(() => timer.scale < 0.999, 500, "reflow includes a bounded scale track");
            theme.reducedMotion = true;
            tryCompare(timer, "reflowing", false);
            compare(timer.offsetX, 0);
            compare(timer.offsetY, 0);
            compare(timer.scale, 1);
            compare(timer.y, 0);
        }
        function test_new_widget_entry_is_bounded_and_stops_when_covered() {
            theme.motionEnabled = true;
            theme.travel = 12;
            theme.fades = true;
            theme.motionOverrides = {ambientFactor: 2};
            theme.widgetEnabled = ["clock", "timer", "memo"];
            const card = findChild(board, "widget-memo");
            verify(card !== null);
            tryVerify(() => card.visible && card.entering);
            verify(card.scale <= 1 && card.scale >= 0.94);
            verify(card.y + card.offsetY + card.entryOffsetY >= -0.01);
            verify(card.y + card.offsetY + card.entryOffsetY + card.height <= board.boardHeight + 0.01);
            board.presentationActive = false;
            compare(card.entering, false);
            compare(card.opacity, 1);
            compare(card.scale, 1);
            board.presentationActive = true;
            compare(card.entering, false, "revealing the desktop does not replay existing widgets");
            theme.fades = false;
        }
        function test_visibility_and_reordering_follow_settings() {
            compare(board.widgetIds.join(","), "clock,timer");
            theme.widgetEnabled = ["clock", "timer", "memo", "media"];
            theme.widgetOrder = ["memo", "media", "timer", "clock"];
            compare(board.widgetIds.join(","), "memo,media,timer,clock");
            for (const id of board.widgetIds) verify(findChild(board, "widget-" + id) !== null);
            theme.widgetEnabled = ["media"];
            compare(board.widgetIds.join(","), "media");
        }
        function test_calendar_flag_only_when_the_page_opened() {
            const button = findChild(board, "widgetOpenCalendar");
            scene.refuse = true;
            scene.calendarOpen = false;
            board.openCalendar();
            compare(scene.calendarOpen, false, "a refused open leaves no calendar behind");
            scene.refuse = false;
            board.openCalendar();
            compare(scene.openedPage, "controls");
            compare(scene.calendarOpen, true);
            scene.calendarOpen = false;
        }
        function test_covered_board_rests_its_mascot() {
            const mascot = findChild(board, "boardMascot");
            verify(mascot !== null);
            compare(mascot.presentationActive, true);
            compare(mascot.interactive, true);
            const target = findChild(mascot, "mascotTouchTarget");
            verify(target !== null && target.enabled);
            board.presentationActive = false;
            compare(target.enabled, false);
            compare(mascot.presentationVisible, false, "no breathing or blinking behind a maximized window");
            compare(findChild(mascot, "mascotBreathing").running, false);
            board.presentationActive = true;
            compare(mascot.presentationActive, true);
        }
        function test_clock_format_and_plain_text_memo() {
            theme.widgetEnabled = ["clock", "memo"];
            wait(20);
            const time = findChild(board, "widgetTime");
            compare(time.text, "18:30");
            theme.widgetClockFormat = "12h";
            verify(time.text.includes("6:30"));
            theme.memo = "<b>태그가 아닌 메모</b>\n둘째 줄";
            const note = findChild(board, "widgetMemoPreview");
            compare(note.text, theme.memo);
            compare(note.textFormat, Text.PlainText);
            compare(findChild(board, "widgetClockMemo").visible, false);
            theme.widgetEnabled = ["clock"];
            wait(20);
            compare(findChild(board, "widgetClockMemo").visible, true);
            compare(findChild(board, "widgetClockMemo").text, "<b>태그가 아닌 메모</b>");
        }
        function test_clock_compact_korean_period_and_date_fit_beside_mascot() {
            const previousScale = theme.typeScale, previousFamily = theme.fontFamily;
            const previousDate = clock.date;
            try {
                tryCompare(koreanWrap, "ready", true);
                theme.fontFamily = koreanWrap.family;
                theme.typeScale = {caption: 18, control: 21, body: 22, section: 34};
                theme.widgetSize = "compact";
                theme.widgetClockFormat = "12h";
                viewport.width = 300;
                clock.date = new Date(2026, 11, 31, 23, 59);
                const time = findChild(board, "widgetTime");
                verify(!!time);
                compare(time.text, "11:59");
                const period = findChild(board, "widgetClockPeriod");
                const date = findChild(board, "widgetClockDate");
                const mascot = findChild(board, "boardMascot");
                verify(!!period && !!date && !!mascot);
                compare(period.text, "오후");
                compare(date.text, "12월 31일 목요일");
                tryVerify(() => date.width > 0 && !date.truncated && !time.truncated
                    && time.contentWidth <= time.width + 1 && !period.truncated);
                verify(time.mapToItem(mascot, time.width, 0).x <= 0);
                verify(mascot.width >= 48 && mascot.height >= 48);
                clock.date = new Date(2027, 0, 1, 0, 0);
                compare(period.text, "오전");
                compare(time.text, "12:00");
                compare(date.text, "1월 1일 금요일");
                theme.widgetClockFormat = "24h";
                compare(period.visible, false);
                compare(time.text, "00:00");
            } finally {
                clock.date = previousDate;
                theme.typeScale = previousScale;
                theme.fontFamily = previousFamily;
            }
        }
        function test_clock_week_follows_preference_midnight_and_calendar_action() {
            const previousDate = clock.date;
            try {
                theme.calendarWeekStart = "monday";
                clock.date = new Date(2026, 11, 31, 23, 59);
                const button = findChild(board, "widgetOpenCalendar");
                verify(!!button && button.width >= 48 && button.height >= 48);
                const first = findChild(button, "widgetWeekDate_0");
                const fourth = findChild(button, "widgetWeekDate_3");
                const fifth = findChild(button, "widgetWeekDate_4");
                verify(!!first && !!fourth && !!fifth);
                compare(first.text, "28");
                compare(fourth.text, "31");
                compare(fifth.text, "1");
                compare(fourth.color, theme.berry);
                clock.date = new Date(2027, 0, 1, 0, 0);
                compare(fifth.color, theme.berry);
                verify(fourth.color !== theme.berry);
                theme.calendarWeekStart = "sunday";
                compare(first.text, "27");
                compare(fifth.text, "31");
                button.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                tryCompare(scene, "calendarOpen", true);
                compare(scene.openedPage, "controls");
                theme.widgetOrder = ["clock", "calendar"];
                theme.widgetEnabled = theme.widgetOrder;
                tryCompare(button, "visible", false);
                tryVerify(() => !findChild(button, "widgetWeekDate_0"));
            } finally {
                scene.calendarOpen = false;
                theme.calendarWeekStart = "system";
                clock.date = previousDate;
            }
        }
        function test_clock_releases_disabled_mascot_and_gives_time_the_space() {
            const time = findChild(board, "widgetTime");
            verify(!!time);
            const originalWidth = time.width;
            theme.widgetShowMascot = false;
            tryVerify(() => !findChild(board, "boardMascot"), 500);
            tryVerify(() => time.width > originalWidth);
            theme.widgetShowMascot = true;
            tryVerify(() => !!findChild(board, "boardMascot"));
            tryCompare(time, "width", originalWidth);
        }
        function test_covered_board_suspends_countdown_readouts_and_catches_up() {
            const status = findChild(board, "widgetClockStatus");
            const readout = findChild(board, "widgetTimerReadout");
            verify(!!status && !!readout);
            countdown.start(5);
            countdown.togglePause();
            const before = status.text;
            compare(readout.text, "05:00");
            try {
                board.presentationActive = false;
                countdown.subtractMinute();
                compare(countdown.remaining, 240);
                compare(readout.text, "05:00");
                compare(status.text, before);
            } finally {
                board.presentationActive = true;
            }
            compare(readout.text, "04:00");
            verify(status.text.includes("04:00"));
        }
        function test_timer_and_memo_actions_use_the_shared_state() {
            theme.widgetEnabled = ["timer", "memo"];
            wait(20);
            const focus = findChild(board, "widgetTimerFocus");
            verify(focus.width >= 48 && focus.height >= 48);
            mouseClick(focus);
            compare(countdown.focus, true);
            const pause = findChild(board, "widgetTimerPause");
            mouseClick(pause);
            compare(countdown.paused, true);
            pause.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(countdown.running, true);
            const memo = findChild(board, "widgetMemoEdit");
            mouseClick(memo);
            compare(scene.openedPage, "memo");
            const settings = findChild(board, "widgetSettings");
            mouseClick(settings);
            compare(scene.openedPage, "appearance");
        }
        function test_timer_subtract_minute_in_widget() {
            theme.widgetEnabled = ["timer"];
            countdown.start(3);
            countdown.pause();
            const less = findChild(board,"widgetTimerSubtractMinute");
            tryVerify(() => less && less.visible && less.enabled && less.width >= 48 && less.height >= 48);
            less.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(countdown.total,120);
            mouseClick(less);
            compare(countdown.total,60);
            verify(!less.enabled && countdown.paused && !countdown.finished);
            mouseClick(findChild(board,"widgetTimerAddMinute"));
            verify(less.enabled);
            compare(countdown.total,120);
        }
        function test_board_has_one_settings_entry_and_states_instead_of_filler() {
            theme.widgetEnabled = ["clock", "timer", "memo", "media"];
            wait(20);
            let gears = 0;
            for (const id of board.widgetIds) {
                const card = findChild(board, "widget-" + id);
                const gear = findChild(card, "widgetSettings");
                if (gear && gear.visible) gears++;
            }
            compare(gears, 1, "one widget settings entry for the whole board");
            compare(findChild(findChild(board, "widget-clock"), "widgetSettings").visible, true);
            compare(findChild(board, "widgetClockStatus").visible, false, "no greeting filler when nothing is happening");
            compare(findChild(board, "widgetTimerReadout").visible, false, "an idle timer has no slogan");
            compare(findChild(board, "widgetMemoPreview").visible, false);
            compare(findChild(board, "widgetMemoEdit").text, "메모 쓰기");
            theme.memo = "우유 사기";
            compare(findChild(board, "widgetMemoEdit").text, "편집");
            compare(findChild(board, "widgetOpenCalendar").visible, true);
            countdown.start(5);
            compare(findChild(board, "widgetClockStatus").visible, true);
            compare(findChild(board, "widgetTimerReadout").visible, true);
        }
        function test_completed_plain_timer_repeats_in_widget_and_restores_focus() {
            theme.widgetEnabled = ["timer"];
            verify(countdown.startSeconds(90));
            countdown.add(1);
            countdown.tick(countdown.endsAt);
            wait(20);
            const repeat = findChild(board, "widgetTimerRepeat");
            const pause = findChild(board, "widgetTimerPause");
            verify(repeat.visible && repeat.enabled && repeat.strong);
            verify(repeat.width >= 48 && repeat.height >= 48);
            compare(findChild(board, "widgetTimerReadout").text, "02:30 완료");
            verify(findChild(board, "widgetTimerBreak").visible);
            repeat.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(countdown.total, 150);
            compare(countdown.remaining, 150);
            verify(countdown.running && !countdown.finished && !countdown.focus);
            tryVerify(() => pause.activeFocus);
            verify(!repeat.visible);
            countdown.cancel();
            countdown.startFocus(5);
            countdown.tick(countdown.endsAt);
            verify(!repeat.visible);
            verify(findChild(board, "widgetTimerBreak").visible);
        }
        function test_completed_focus_can_start_the_configured_break() {
            theme.widgetEnabled = ["timer"];
            countdown.startFocus(5);
            countdown.tick(countdown.endsAt);
            wait(20);
            mouseClick(findChild(board, "widgetTimerBreak"));
            compare(countdown.running, true);
            compare(countdown.total, theme.breakMinutes * 60);
            compare(countdown.focus, false);
            compare(countdown.rest, true, "the break is not shown as a plain timer");
            compare(findChild(board, "widget-timer").item.title, "휴식");
        }
        function test_media_control_tracks_pause_and_capabilities() {
            theme.widgetEnabled = ["media"];
            wait(20);
            const toggle = findChild(board, "widgetMediaToggle");
            mouseClick(toggle);
            compare(media.playing, false);
            compare(media.toggles, 1);
            compare(toggle.symbol, "play");
            media.canToggle = false;
            mouseClick(toggle);
            compare(media.toggles, 1);
        }
        function test_widget_transport_ignores_stale_press_and_accepts_fresh_input() {
            theme.widgetEnabled = ["media"];
            wait(20);
            const previous = findChild(board, "widgetMediaPrevious");
            const toggle = findChild(board, "widgetMediaToggle");
            const next = findChild(board, "widgetMediaNext");
            for (const button of [previous, toggle, next]) {
                verify(button.width >= 48 && button.height >= 48);
                verify(findChild(button, "mediaActionGuard") !== null);
                compare(button.action, null);
            }
            const guard = findChild(next, "mediaActionGuard");
            mousePress(next);
            verify(guard.held);
            media.trackKey = "track:2";
            verify(guard.invalidated);
            mouseRelease(next);
            compare(media.nextCalls, 0);

            mousePress(previous);
            media.player = widgetPlayerB;
            wait(0);
            media.player = widgetPlayerA;
            wait(0);
            mouseRelease(previous);
            compare(media.previousCalls, 0);

            mousePress(toggle);
            media.playing = false;
            mouseRelease(toggle);
            compare(media.toggles, 0);
            compare(media.playing, false);
            mouseClick(next);
            compare(media.nextCalls, 1);
            previous.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(media.previousCalls, 1);
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(media.toggles, 1);
            compare(media.playing, true);
        }
        function test_narrow_short_viewport_scrolls_to_all_four_widgets() {
            theme.widgetEnabled = ["clock", "timer", "memo", "media"];
            theme.widgetSize = "compact";
            viewport.width = 300;
            viewport.height = 260;
            wait(30);
            verify(board.implicitHeight > viewport.height);
            compare(board.width, viewport.availableWidth);
            verify(viewport.contentHeight > viewport.availableHeight);
            viewport.contentItem.contentY = viewport.contentHeight - viewport.availableHeight;
            wait(20);
            const toggle = findChild(board, "widgetMediaToggle");
            const point = toggle.mapToItem(viewport, toggle.width / 2, toggle.height / 2);
            verify(point.y >= 0 && point.y <= viewport.height, "last card stays reachable by scrolling");
            mouseClick(toggle);
            compare(media.toggles, 1);
        }
    }
    TestCase {
        name: "DesktopWidgetFit"
        when: windowShown
        readonly property var four: ["clock", "timer", "memo", "media"]
        function init() {
            countdown.cancel();
            theme.widgetOrder = ["clock", "timer", "memo", "media"];
            theme.widgetEnabled = four;
            theme.widgetSize = "comfortable";
            theme.memo = "첫 줄\n둘째 줄\n셋째 줄\n넷째 줄\n다섯째 줄";
            media.present = true;
            fitBoard.alignBottom = false;
            fitBoard.alignRight = false;
            theme.widgetWidth = "standard";
            theme.widgetSpacing = "normal";
            theme.widgetColumnLimit = 0;
            theme.widgetFlow = "reading";
        }
        function cleanup() {
            theme.widgetWidth = "standard";
            theme.widgetSpacing = "normal";
            theme.widgetColumnLimit = 0;
            theme.widgetFlow = "reading";
            fitBoard.alignRight = false;
            fitBoard.visible = false; fitBoard.fitWidth = 0; fitBoard.fitHeight = 0; theme.memo = ""; }
        function settle() {
            // Two passes: a compaction re-measures the cards once.
            for (let i = 0; i < 4; i++) wait(30);
        }
        function card(id) { return findChild(fitBoard, "widget-" + id); }
        function cardHeight(id) { return card(id).item.implicitHeight; }
        function assertWhole() {
            for (const id of fitBoard.widgetIds) {
                const item = card(id);
                if (!item.visible) continue;
                verify(item.y >= 0 && item.y + cardHeight(id) <= fitBoard.fitHeight + 0.5,
                       id + " is drawn whole: " + item.y + "+" + cardHeight(id) + " <= " + fitBoard.fitHeight);
                verify(item.x + item.width <= fitBoard.fitWidth + 0.5, id + " stays inside the width");
                compare(fitBoard.implicitHeight <= fitBoard.fitHeight + 0.5, true);
            }
        }
        function test_input_items_follow_visibility_and_delegate_lifecycle() {
            fitBoard.visible = true;
            fitBoard.presentationActive = true;
            fitBoard.fitWidth = 1200;
            fitBoard.fitHeight = 2000;
            settle();
            const clock = card("clock");
            compare(fitBoard.inputItem("clock"), clock);
            verify(fitBoard.inputItem("unknown") === null);
            theme.widgetEnabled = ["timer", "memo", "media"];
            settle();
            verify(fitBoard.inputItem("clock") === null);
            theme.widgetEnabled = four;
            settle();
            verify(fitBoard.inputItem("clock") !== null);
            fitBoard.presentationActive = false;
            verify(fitBoard.inputItem("clock") === null);
            fitBoard.presentationActive = true;
            fitBoard.visible = false;
            verify(fitBoard.inputItem("clock") === null);
            fitBoard.visible = true;
            fitBoard.fitHeight = 1;
            settle();
            verify(fitBoard.inputItem("clock") === null);
        }
        function test_omitted_calendar_keeps_shortcut_without_resizing_the_clock() {
            fitBoard.visible = true;
            theme.widgetOrder = ["clock", "calendar"];
            theme.widgetEnabled = theme.widgetOrder;
            theme.widgetSize = "compact";
            fitBoard.fitWidth = 380;
            fitBoard.fitHeight = 1000;
            settle();
            compare(fitBoard.shownIds.join(), "clock,calendar");
            const height = cardHeight("clock");
            const both = fitBoard.implicitHeight;
            for (const limit of [height + 1, both, both - 1, both]) {
                fitBoard.fitHeight = limit;
                settle();
                const omitted = limit < both;
                compare(fitBoard.shownIds.join(), omitted ? "clock" : "clock,calendar");
                compare(cardHeight("clock"), height);
                compare(fitBoard.layoutPending, false);
                assertWhole();
                const shortcut = findChild(card("clock"), "widgetClockCalendarShortcut");
                compare(!!shortcut && shortcut.visible, omitted);
                if (omitted) {
                    verify(shortcut.width >= 48 && shortcut.height >= 48);
                    shortcut.forceActiveFocus(Qt.TabFocusReason);
                    keyClick(Qt.Key_Return);
                    tryCompare(scene, "calendarOpen", true);
                    scene.calendarOpen = false;
                }
            }
        }
        function test_settings_header_cannot_oscillate_at_fit_boundary() {
            // The fit fixture is intentionally hidden in other tests.
            fitBoard.visible = true;
            theme.widgetOrder = ["clock", "timer", "memo", "media"];
            theme.widgetEnabled = ["clock"];
            theme.widgetSize = "compact";
            fitBoard.fitWidth = 380;
            fitBoard.fitHeight = 1000;
            settle();
            const frame = card("clock").item;
            const gear = findChild(frame, "widgetSettings");
            verify(gear.visible);
            verify(frame.heightWithSettings > frame.heightWithoutSettings);
            const limit = (frame.heightWithSettings + frame.heightWithoutSettings) / 2;
            fitBoard.fitHeight = limit;
            for (let i = 0; i < 8; i++) {
                wait(30);
                compare(fitBoard.shownIds.length, 0);
                compare(fitBoard.omittedIds.join(), "clock");
            }
            fitBoard.fitHeight = frame.heightWithSettings + 1;
            settle();
            compare(fitBoard.shownIds.join(), "clock");
            verify(gear.visible && gear.height >= 48);
            assertWhole();
        }
        function test_room_to_spare_keeps_one_comfortable_column() {
            fitBoard.fitWidth = 1200;
            fitBoard.fitHeight = 2000;
            settle();
            compare(fitBoard.compact, false);
            compare(fitBoard.columnCount, 1);
            compare(fitBoard.columnWidth, 368);
            compare(fitBoard.shownIds.join(), four.join());
            compare(fitBoard.omittedIds.length, 0);
            assertWhole();
        }
        function test_short_wide_area_flows_into_more_columns_in_order() {
            fitBoard.fitWidth = 1600;
            fitBoard.fitHeight = 320;
            settle();
            compare(fitBoard.compact, false, "columns are used before cards shrink: "
                    + four.map(id => id + "=" + cardHeight(id)).join(" "));
            verify(fitBoard.columnCount > 1);
            compare(fitBoard.omittedIds.length, 0);
            assertWhole();
            // The user's order reads down each column, then across.
            const ids = fitBoard.shownIds.slice().sort((a, b) => card(a).x - card(b).x || card(a).y - card(b).y);
            compare(ids.join(), four.join());
            compare(fitBoard.implicitWidth, fitBoard.columnCount * 368 + (fitBoard.columnCount - 1) * 12);
        }
        function test_no_room_compacts_then_leaves_out_whole_cards_from_the_end() {
            fitBoard.fitWidth = 380;
            fitBoard.fitHeight = 420;
            settle();
            compare(fitBoard.compact, true, "cards compact when the chosen size cannot hold them");
            compare(fitBoard.columnWidth, 300);
            verify(fitBoard.omittedIds.length > 0);
            const kept = four.slice(0, four.length - fitBoard.omittedIds.length);
            compare(fitBoard.shownIds.join(), kept.join(), "the last cards in the order are left out first");
            for (const id of fitBoard.omittedIds) compare(card(id).visible, false);
            assertWhole();
            // Room again: everything returns at the chosen size.
            fitBoard.fitHeight = 2000;
            settle();
            compare(fitBoard.omittedIds.length, 0);
            compare(fitBoard.compact, false);
        }
        function test_repeated_rotation_keeps_whole_widgets_and_recovers_order() {
            for (let cycle = 0; cycle < 5; ++cycle) {
                fitBoard.fitWidth = 1600;
                fitBoard.fitHeight = 320;
                settle();
                assertWhole();
                compare(fitBoard.shownIds.concat(fitBoard.omittedIds).join(), four.join());
                fitBoard.fitWidth = 380;
                fitBoard.fitHeight = 700;
                settle();
                assertWhole();
                compare(fitBoard.shownIds.concat(fitBoard.omittedIds).join(), four.join());
            }
            fitBoard.fitWidth = 1200;
            fitBoard.fitHeight = 2000;
            settle();
            compare(fitBoard.shownIds.join(), four.join());
            compare(fitBoard.omittedIds.length, 0);
            compare(fitBoard.compact, false);
            assertWhole();
        }

        function test_density_reprobes_when_live_card_content_shrinks() {
            fitBoard.visible = true;
            theme.widgetEnabled = ["memo","clock"];
            theme.widgetOrder = ["memo","clock","timer","media"];
            theme.memo = "첫 줄\n둘째 줄\n셋째 줄\n넷째 줄\n다섯째 줄";
            fitBoard.fitWidth = 380;
            fitBoard.fitHeight = 2000;
            settle();
            const tall = fitBoard.implicitHeight;
            theme.memo = "";
            settle();
            const short = fitBoard.implicitHeight;
            verify(short < tall);
            theme.memo = "첫 줄\n둘째 줄\n셋째 줄\n넷째 줄\n다섯째 줄";
            fitBoard.fitHeight = Math.floor((tall+short)/2);
            settle();
            verify(fitBoard.autoCompact);
            theme.memo = "";
            tryCompare(fitBoard,"autoCompact",false);
            settle();
            compare(fitBoard.shownIds.join(),"memo,clock");
            assertWhole();
        }
        function test_measured_layout_report_matches_live_cards_and_does_not_include_content() {
            fitBoard.visible = true;
            fitBoard.fitWidth = 1400;
            fitBoard.fitHeight = 500;
            fitBoard.alignRight = true;
            fitBoard.alignBottom = true;
            theme.widgetFlow = "edge";
            theme.memo = "비공개 내용";
            settle();
            const report = fitBoard.layoutReport;
            verify(report !== null);
            compare(report.cards.map(c=>c.id).join(),fitBoard.shownIds.join());
            compare(report.omitted.join(),fitBoard.omittedIds.join());
            verify(!JSON.stringify(report).includes("비공개 내용"));
            const dx = fitBoard.fitWidth-fitBoard.implicitWidth;
            const dy = fitBoard.fitHeight-fitBoard.implicitHeight;
            for(const entry of report.cards) {
                const item = card(entry.id);
                fuzzyCompare(entry.x,item.x+dx,0.5);
                fuzzyCompare(entry.y,item.y+dy,0.5);
                fuzzyCompare(entry.height,item.item.implicitHeight,0.5);
            }
            theme.widgetLayouts = ({"DP-1":report});
            const settings = createTemporaryObject(widgetSettings,root,{theme:theme});
            verify(settings !== null);
            const status = findChild(settings,"widgetMeasuredStatus");
            verify(status.text.includes("DP-1"));
            const map = findChild(settings,"widgetLayoutMap");
            verify(map !== null);
            verify(waitForRendering(map));
            verify(grabImage(map).width > 0);
            theme.widgetLayouts = ({});
        }
        function test_custom_board_geometry_and_edge_flow_keep_card_instances() {
            fitBoard.visible = true;
            fitBoard.fitWidth = 1600;
            fitBoard.fitHeight = 320;
            settle();
            const first = card("clock");
            verify(first !== null);
            theme.widgetWidth = "wide";
            theme.widgetSpacing = "airy";
            theme.widgetColumnLimit = 2;
            theme.widgetFlow = "edge";
            fitBoard.alignRight = true;
            settle();
            verify(fitBoard.columnCount <= 2);
            compare(fitBoard.gap,20);
            compare(fitBoard.columnWidth,fitBoard.compact ? 352 : 420);
            compare(card("clock"),first);
            if (fitBoard.shownIds.includes("clock"))
                compare(first.x,(fitBoard.columnCount-1)*(fitBoard.columnWidth+fitBoard.gap));
            assertWhole();
            fitBoard.fitHeight = 2000;
            settle();
            compare(fitBoard.compact,false);
            compare(fitBoard.columnCount,1);
            compare(fitBoard.columnWidth,420);
            compare(card("clock"),first);
            assertWhole();
        }
        function test_bottom_placement_hangs_columns_from_the_bottom() {
            fitBoard.alignBottom = true;
            fitBoard.fitWidth = 1200;
            fitBoard.fitHeight = 320;
            settle();
            for (const id of fitBoard.shownIds) {
                const item = card(id);
                const last = fitBoard.shownIds.filter(other => card(other).x === item.x)
                    .every(other => card(other).y + cardHeight(other) <= item.y + cardHeight(id) + 0.5);
                if (last) compare(Math.round(item.y + cardHeight(id)), Math.round(fitBoard.implicitHeight));
            }
            assertWhole();
        }
        function test_chosen_compact_size_is_kept() {
            theme.widgetSize = "compact";
            fitBoard.fitWidth = 1200;
            fitBoard.fitHeight = 2000;
            settle();
            compare(fitBoard.compact, true);
            compare(fitBoard.autoCompact, false);
            compare(fitBoard.columnWidth, 300);
        }
        function test_all_eleven_fit_whole_on_a_roomy_desktop() {
            const all = four.concat(["calendar", "tasks", "weather", "system", "shortcuts", "dday", "habit"]);
            theme.widgetOrder = all;
            theme.widgetEnabled = all;
            fitBoard.fitWidth = 1600;
            fitBoard.fitHeight = 1000;
            settle();
            compare(fitBoard.shownIds.join(), all.join());
            for (const id of all) {
                const item = card(id);
                verify(item.item && cardHeight(id) > 0, id + " is instantiated");
                verify(item.y >= 0 && item.y + cardHeight(id) <= fitBoard.fitHeight + 0.5);
                verify(item.x >= 0 && item.x + item.width <= fitBoard.fitWidth + 0.5);
            }
        }
        function test_collapsed_desktop_area_omits_cards() {
            fitBoard.fitToAvailableSpace = true;
            fitBoard.fitWidth = 800;
            fitBoard.fitHeight = 0;
            settle();
            compare(fitBoard.shownIds.length, 0);
            compare(fitBoard.omittedIds.join(), four.join());
            compare(fitBoard.implicitHeight, 0);
            fitBoard.fitToAvailableSpace = false;
        }
    }
}
