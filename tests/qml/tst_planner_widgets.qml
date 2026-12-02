// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 420
    height: 760
    property string panel: "calendar"
    Shell.Config { id: config }
    Shell.TasksState { id: firstScreen; theme: config }
    Shell.TasksState { id: secondScreen; theme: config }
    QtObject { id: boardClock; property date date: new Date(2024, 1, 28, 12) }
    QtObject {
        id: boardShell
        property var theme: config
        property var shellTimer: null
        property var clock: boardClock
        property color panelColor: config.surfaceColor(false, "panel")
        function openPage(name) {}
        function openCustomization(name) {}
    }
    Component {
        id: boardComponent
        Shell.WidgetBoard { shell: boardShell; width: 380 }
    }
    Shell.FocusScrollView {
        id: calendarScroll
        width: 300
        height: 700
        visible: root.panel === "calendar"
        Shell.CalendarWidget {
            id: calendar
            width: calendarScroll.availableWidth
            theme: config
            today: new Date(2024, 1, 28, 12)
            locale: Qt.locale("en_GB")
        }
    }
    Shell.FocusScrollView {
        id: taskScroll
        width: 300
        height: 700
        visible: root.panel === "tasks"
        Shell.TasksWidget {
            id: tasks
            width: taskScroll.availableWidth
            theme: config
        }
    }
    TestCase {
        name: "PlannerWidgets"
        when: windowShown
        readonly property var store: findChild(config, "settingsStore")
        readonly property var entry: findChild(tasks, "taskEntry")
        function init() {
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.settingsWritable = true;
            config.applyOptions(config.normalized({animationsEnabled: false}));
            config.settingsMessage = "";
            store.writeCount = 0;
            store.persistedText = "";
            tasks.pendingAdd = "";
            tasks.submittedDraft = "";
            tasks.submissionMessage = "";
            tasks.state.message = "";
            firstScreen.message = "";
            secondScreen.message = "";
            entry.clear();
            root.panel = "calendar";
            calendar.locale = Qt.locale("en_GB");
            calendar.today = new Date(2024, 1, 28, 12);
            calendar.showToday();
            calendarScroll.height = 700;
            taskScroll.height = 700;
            calendarScroll.scrollToTop();
            taskScroll.scrollToTop();
            wait(20);
        }
        function cleanup() {
            tasks.pendingAdd = "";
            config.pendingOptions = null;
            config.queuedOptions = null;
        }
        function finishWrites() {
            for (let attempt = 0; attempt < 10 && config.optionsSaving; attempt++) {
                if (config.pendingOptions) store.finishSave();
                else config.flushOptions();
                wait(0);
            }
            compare(config.optionsSaving, false);
        }
        function compareDate(value, year, month, day) {
            compare(value.getFullYear(), year);
            compare(value.getMonth(), month);
            compare(value.getDate(), day);
        }
        function selectedDay() { return findChild(calendar, "calendarDay_" + calendar.selectedIndex); }
        function submitDraft(text) {
            root.panel = "tasks";
            wait(10);
            entry.text = text;
            entry.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(tasks.pendingAdd !== "");
        }

        function test_calendar_month_navigation_clamps_leap_and_year_boundaries() {
            calendar.select(new Date(2024, 0, 31, 12), false);
            mouseClick(findChild(calendar, "calendarNext"));
            compareDate(calendar.selectedDate, 2024, 1, 29);
            calendar.select(new Date(2023, 0, 31, 12), false);
            mouseClick(findChild(calendar, "calendarNext"));
            compareDate(calendar.selectedDate, 2023, 1, 28);
            calendar.select(new Date(2024, 11, 31, 12), false);
            calendar.moveMonth(1, false);
            compareDate(calendar.selectedDate, 2025, 0, 31);
            mouseClick(findChild(calendar, "calendarToday"));
            compareDate(calendar.selectedDate, 2024, 1, 28);
        }
        function test_widget_materials_preserve_calendar_and_task_semantic_colors() {
            config.applyOptions(config.normalized({animationsEnabled: false, material: "glass",
                surfaceRoundness: 40, surfaceMaterials: {widget: "knit", control: "jelly"},
                effectLayers: ["stitches"], effectStrength: 85,
                widgetOrder: ["calendar", "tasks"], widgetEnabled: ["calendar", "tasks"],
                calendarWeekStart: "monday", tasksShowCompleted: true,
                tasks: [{id: "finished", text: "완료한 할 일", done: true}]}));
            root.panel = "board";
            const board = createTemporaryObject(boardComponent, root, {x: 20, y: 20});
            verify(board !== null);
            for (const name of ["calendar", "tasks"]) {
                const loader = findChild(board, "widget-" + name);
                verify(loader !== null);
                tryVerify(() => loader.item !== null);
                const frame = loader.item;
                compare(frame.surfaceRole, "widget");
                compare(frame.finish, "knit");
                compare(frame.activeEffects.join(","), "stitches");
                compare(frame.radius, 40);
                compare(frame.color.a, 1, "desktop widgets keep an opaque text bed");
                verify(Qt.colorEqual(frame.color, config.surfaceColor(false, "widget")));
                board.y = 20 - loader.y;
                verify(waitForRendering(frame));
                tryVerify(() => !Qt.colorEqual(grabImage(frame).pixel(45, 5), frame.color),
                    1000, "the actual knit and stitch edge has painted");
            }
            let day = null;
            for (let index = 0; index < 42 && !day; ++index) {
                const candidate = findChild(board, "calendarDay_" + index);
                if (candidate && candidate.selected) day = candidate;
            }
            verify(day !== null && day.selected && day.currentDay);
            verify(Qt.colorEqual(day.background.color, config.berry));
            verify(Qt.colorEqual(day.contentItem.color, config.paper));
            const complete = findChild(board, "taskToggle_finished");
            verify(complete !== null);
            compare(complete.background.surfaceRole, "control");
            compare(complete.background.finish, "jelly");
            const mark = complete.contentItem.children[0];
            const label = complete.contentItem.children[1];
            verify(Qt.colorEqual(mark.color, config.berry));
            verify(Qt.colorEqual(mark.children[0].color, config.paper));
            compare(mark.children[0].visible, true);
            compare(String(label.color), String(config.secondary));
            compare(label.font.strikeout, true);
        }
        function test_calendar_locale_and_week_start_override() {
            compare(calendar.firstWeekday, 1, "British locale starts Monday");
            compare(findChild(calendar, "calendarSelectedDate").text, "Wednesday, 28 February 2024", "a calendar date never exposes the internal noon time");
            calendar.locale = Qt.locale("en_US");
            compare(calendar.firstWeekday, 0, "US locale starts Sunday");
            config.calendarWeekStart = "monday";
            compare(calendar.firstWeekday, 1);
            calendar.select(new Date(2024, 8, 1, 12), false);
            compareDate(calendar.firstCell, 2024, 7, 26);
            config.calendarWeekStart = "sunday";
            compareDate(calendar.firstCell, 2024, 8, 1);
        }
        function test_calendar_keyboard_reveals_full_48px_dates_at_300px_width() {
            config.calendarWeekStart = "monday";
            calendar.select(new Date(2024, 8, 2, 12), true);
            wait(20);
            for (let index = 0; index < 42; index++) {
                const day = findChild(calendar, "calendarDay_" + index);
                verify(day.width >= 48 && day.height >= 48, "every date remains a 48px touch target");
            }
            keyClick(Qt.Key_End);
            wait(20);
            compareDate(calendar.selectedDate, 2024, 8, 8);
            const sunday = selectedDay();
            const point = sunday.mapToItem(calendar.gridViewport, 0, 0);
            verify(point.x >= -1 && point.x + sunday.width <= calendar.gridViewport.width + 1);
            verify(calendar.gridViewport.contentX > 0);
            keyClick(Qt.Key_Home);
            wait(20);
            compareDate(calendar.selectedDate, 2024, 8, 2);
            compare(calendar.gridViewport.contentX, 0);
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_PageUp);
            wait(20);
            compareDate(calendar.selectedDate, 2024, 7, 9);
            keyClick(Qt.Key_PageDown, Qt.ShiftModifier);
            wait(20);
            compareDate(calendar.selectedDate, 2025, 7, 9);
            keyClick(Qt.Key_Tab);
            verify(findChild(calendar, "calendarToday").activeFocus, "Tab leaves the date grid after one date");
        }
        function test_calendar_midnight_only_follows_today_until_browsing() {
            calendar.showToday();
            calendar.today = new Date(2024, 1, 29, 0);
            compareDate(calendar.selectedDate, 2024, 1, 29);
            calendar.moveMonth(1, false);
            calendar.today = new Date(2024, 2, 1, 0);
            compareDate(calendar.selectedDate, 2024, 2, 29);
            calendar.showToday();
            compareDate(calendar.selectedDate, 2024, 2, 1);
        }
        function test_task_operations_merge_two_screens_and_other_pending_settings() {
            const a = firstScreen.add("첫 화면의 할 일");
            const b = secondScreen.add("다른 화면의 할 일");
            verify(a && b && a !== b);
            firstScreen.toggle(a);
            secondScreen.toggle(a);
            firstScreen.toggle(b);
            config.setOption("flavour", "Mint");
            compare(firstScreen.items.length, 2);
            compare(secondScreen.items[0].done, false, "two quick toggles preserve the latest intent");
            compare(secondScreen.items[1].done, true);
            compare(config.tasks.length, 0, "queued tasks are not treated as durable");
            finishWrites();
            compare(config.tasks.length, 2);
            compare(config.tasks[0].done, false);
            compare(config.tasks[1].done, true);
            compare(config.flavour, "Mint");
            compare(JSON.parse(store.persistedText).tasks[1].text, "다른 화면의 할 일");
            config.applyOptions(config.normalized(JSON.parse(store.persistedText)));
            compare(firstScreen.items[1].id, b, "reloaded data keeps stable task IDs");
        }
        function test_task_input_clears_only_after_successful_save() {
            submitDraft("  렌더 결과 확인  ");
            compare(tasks.state.items[0].text, "렌더 결과 확인");
            compare(config.tasks.length, 0);
            compare(entry.text, "  렌더 결과 확인  ");
            compare(entry.readOnly, true);
            keyClick(Qt.Key_X);
            compare(entry.text, "  렌더 결과 확인  ", "typing cannot replace an uncommitted draft");
            keyClick(Qt.Key_Return);
            compare(tasks.state.items.length, 1, "Enter cannot duplicate a pending submission");
            finishWrites();
            compare(entry.text, "");
            compare(entry.readOnly, false);
            compare(config.tasks.length, 1);
        }
        function test_task_failed_save_preserves_input_and_can_retry() {
            config.setOption("flavour", "Lavender");
            submitDraft("저장 실패해도 보관할 문장");
            store.failSave();
            compare(tasks.pendingAdd, "");
            compare(tasks.state.items.length, 0);
            compare(entry.text, "저장 실패해도 보관할 문장");
            compare(entry.readOnly, false);
            verify(tasks.submissionMessage !== "");
            keyClick(Qt.Key_Return);
            finishWrites();
            compare(config.tasks.length, 1);
            compare(config.tasks[0].text, "저장 실패해도 보관할 문장");
            compare(entry.text, "");
            compare(config.flavour, "Strawberry", "failed appearance write does not leak into a retry");
        }
        function test_task_failure_after_an_earlier_appearance_save_keeps_draft() {
            config.setOption("flavour", "Lavender");
            submitDraft("두 번째 쓰기의 할 일");
            store.finishSave();
            wait(0);
            compare(config.flavour, "Lavender");
            compare(entry.readOnly, true);
            store.failSave();
            compare(config.tasks.length, 0);
            compare(entry.text, "두 번째 쓰기의 할 일");
            compare(entry.readOnly, false);
        }
        function test_task_filter_complete_delete_and_keyboard_focus() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: false,
                tasks: [{id: "first", text: "첫 번째", done: false}, {id: "second", text: "두 번째", done: false}]}));
            root.panel = "tasks";
            wait(20);
            findChild(tasks, "taskToggle_first").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryVerify(() => findChild(tasks, "taskToggle_second").activeFocus);
            compare(tasks.state.visibleItems.length, 1);
            keyClick(Qt.Key_Space);
            tryCompare(entry, "activeFocus", true);
            compare(tasks.state.visibleItems.length, 0);
            finishWrites();
            config.setOption("tasksShowCompleted", true);
            finishWrites();
            compare(tasks.state.visibleItems.length, 2);
            const remove = findChild(tasks, "taskDelete_first");
            verify(remove.width >= 48 && remove.height >= 48);
            remove.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            finishWrites();
            compare(config.tasks.length, 1);
            compare(config.tasks[0].id, "second");
        }
        function test_delayed_task_save_keeps_keyboard_focus_without_stealing_it_back() {
            config.tasks = [{id: "first", text: "첫 번째", done: false}, {id: "second", text: "두 번째", done: false}];
            root.panel = "tasks";
            wait(20);
            findChild(tasks, "taskToggle_second").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            wait(20);
            const focused = findChild(tasks, "taskToggle_second");
            verify(focused.activeFocus);
            store.finishSave();
            wait(20);
            verify(focused.activeFocus, "persistence cannot recreate the focused task row");
            keyClick(Qt.Key_Tab);
            verify(findChild(tasks, "taskDelete_second").activeFocus);
            findChild(tasks, "taskToggle_first").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            wait(20);
            entry.forceActiveFocus(Qt.TabFocusReason);
            store.finishSave();
            wait(20);
            verify(entry.activeFocus, "saving does not reclaim focus after the user moved on");
        }
        function test_task_bounds_and_read_only_settings() {
            compare(firstScreen.add("   "), "");
            compare(firstScreen.add("x".repeat(161)), "");
            compare(store.writeCount, 0);
            const items = [];
            for (let index = 0; index < 100; index++) items.push({id: "task" + index, text: "할 일 " + index, done: false});
            config.tasks = items;
            compare(firstScreen.add("101번째"), "");
            compare(firstScreen.items.length, 100);
            config.tasks = [{id: "one", text: "읽기 전용", done: false}];
            config.settingsWritable = false;
            root.panel = "tasks";
            wait(20);
            compare(entry.readOnly, true);
            compare(findChild(tasks, "taskToggle_one").enabled, false);
            compare(findChild(tasks, "taskDelete_one").enabled, false);
            compare(firstScreen.toggle("one"), false);
            compare(firstScreen.remove("one"), false);
            compare(config.tasks[0].done, false);
            compare(store.writeCount, 0);
        }
        function test_task_contents_survive_presets_but_never_enter_exports() {
            firstScreen.add("개인적인 할 일 내용");
            config.applyPreset("planner");
            finishWrites();
            compare(config.tasks.length, 1);
            compare(config.tasks[0].text, "개인적인 할 일 내용");
            const exported = config.exportCustomization();
            compare(Object.prototype.hasOwnProperty.call(JSON.parse(exported).settings, "tasks"), false);
            verify(!exported.includes("개인적인"));
            config.saveProfile("내 달력");
            finishWrites();
            compare(Object.prototype.hasOwnProperty.call(config.customProfiles[0].settings, "tasks"), false);
        }
    }
}
