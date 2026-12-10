// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "../../companion-shell" as Shell

Item {
    id: root
    width: 420
    height: 760
    property string panel: "calendar"
    Shell.Config { id: config }
    Shell.TasksState { id: firstScreen; theme: config }
    Shell.TasksState { id: secondScreen; theme: config }
    Component { id: taskDraftFactory; Shell.TasksWidget { width: 300 } }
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
    QtObject { id: memoState; property var theme: config }
    Shell.Memo {
        id: memo
        width: 300
        height: 300
        visible: root.panel === "memo"
        stateModel: memoState
    }
    Component {
        id: selectionSpy
        SignalSpy { target: calendar; signalName: "dateSelected" }
    }
    TestCase {
        name: "PlannerWidgets"
        when: windowShown
        readonly property var store: findChild(config, "settingsStore")
        readonly property var entry: findChild(tasks, "taskEntry")
        function init() {
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.taskEditorDrafts = {};
            config.memoDraft = null;
            memo.saveFailed = false;
            config.settingsWritable = true;
            config.applyOptions(config.normalized({animationsEnabled: false}));
            config.settingsMessage = "";
            store.writeCount = 0;
            store.persistedText = "";
            tasks.pendingAdd = "";
            tasks.pendingEditText = "";
            tasks.pendingClear = [];
            tasks.pendingMove = null;
            tasks.closeOrder(false);
            tasks.pendingUndo = "";
            tasks.pendingUndoFocus = false;
            tasks.undoStack = [];
            tasks.clearTarget = [];
            tasks.rowLimit = 0;
            tasks.closeSearch(false);
            if (tasks.editId) tasks.finishEdit(false, "");
            tasks.submittedDraft = "";
            tasks.submissionMessage = "";
            tasks.state.message = "";
            firstScreen.message = "";
            secondScreen.message = "";
            entry.clear();
            root.panel = "calendar";
            Quickshell.clipboardText = "";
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

        function test_calendar_dday_confirmation_and_save_failure() {
            config.settingsLoaded = true;
            config.applyOptions(config.normalized({animationsEnabled:false,ddayDate:"2024-02-28",ddayTitle:"납품"}));
            const first = selectedDay();
            verify(first.goalDay);
            verify(first.Accessible.name.includes("디데이 납품"));
            calendar.select(new Date(2024,1,29,12),false);
            const button = findChild(calendar,"calendarSetDday");
            const bar = findChild(calendar,"calendarDdayConfirmation");
            tryVerify(() => button.visible && button.enabled && button.width >= 48 && button.height >= 48);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(bar.confirming);
            verify(bar.message.includes("2024-02-28") && bar.message.includes("2024-02-29"));
            compare(store.writeCount,0);
            keyClick(Qt.Key_Escape);
            verify(!bar.confirming);
            compare(config.ddayDate,"2024-02-28");
            verify(calendar.askDday());
            calendar.moveDay(1);
            verify(!bar.confirming);
            verify(!calendar.acceptDday());
            compare(store.writeCount,0);
            calendar.select(new Date(2024,1,29,12),false);
            verify(calendar.askDday());
            bar.accept();
            compare(config.ddayDate,"2024-02-28");
            compare(config.currentOptions().ddayDate,"2024-02-29");
            store.failSave();
            tryCompare(calendar,"pendingDday","");
            compare(config.ddayDate,"2024-02-28");
            verify(calendar.ddayMessage.includes("저장하지 못했습니다"));
            verify(!selectedDay().goalDay);
            verify(calendar.askDday());
            bar.accept();
            finishWrites();
            tryCompare(calendar,"pendingDday","");
            compare(config.ddayDate,"2024-02-29");
            compare(config.ddayTitle,"납품");
            verify(selectedDay().goalDay);
            verify(!button.enabled);
            compare(config.widgetEnabled.includes("dday"),false);
            calendar.moveDay(1);
            config.settingsWritable = false;
            verify(!calendar.askDday());
            verify(!button.enabled);
        }
        function test_calendar_external_goal_change_does_not_steal_date_input_focus() {
            config.settingsLoaded = true;
            config.applyOptions(config.normalized({animationsEnabled:false,ddayDate:"2024-02-28",ddayTitle:"납품"}));
            calendar.select(new Date(2024, 1, 29, 12), false);
            const bar = findChild(calendar, "calendarDdayConfirmation");
            const button = findChild(calendar, "calendarSetDday");
            tryVerify(() => button.visible && button.enabled);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(bar.confirming);
            // The confirmation may stay open while the user edits a date.
            calendar.openJump();
            const field = findChild(calendar, "calendarJumpDate");
            field.text = "2028-02-";
            tryVerify(() => field.activeFocus);
            config.ddayTitle = "새 목표";
            verify(!bar.confirming);
            wait(20);
            verify(field.activeFocus);
            compare(field.text, "2028-02-");
            compare(store.writeCount, 0);
            verify(!calendar.acceptDday());
            field.text = "2028-02-29";
            keyClick(Qt.Key_Return);
            tryVerify(() => selectedDay().activeFocus);
            compareDate(calendar.selectedDate, 2028, 1, 29);
            // If cancellation removes the focused confirmation itself,
            // the opener still receives focus.
            verify(calendar.askDday());
            tryVerify(() => bar.cancelButton.activeFocus);
            config.ddayTitle = "다른 목표";
            verify(!bar.confirming);
            tryVerify(() => button.activeFocus);
            compare(store.writeCount, 0);
        }

        function test_calendar_jump_to_typed_date_and_cancel_without_selection() {
            const month = findChild(calendar, "calendarMonth");
            const field = findChild(calendar, "calendarJumpDate");
            const apply = findChild(calendar, "calendarJumpApply");
            const cancel = findChild(calendar, "calendarJumpCancel");
            const error = findChild(calendar, "calendarJumpError");
            verify(!field.visible);
            month.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryVerify(() => field.visible && field.activeFocus);
            compare(field.text, "2024-02-28");
            compare(field.selectedText, "2024-02-28");
            for (const control of [month, field, apply, cancel]) {
                verify(control.width >= 48 && control.height >= 48);
                const point = control.mapToItem(calendar, 0, 0);
                verify(point.x >= -1 && point.x + control.width <= calendar.width + 1);
            }
            field.text = "2027-02-29";
            keyClick(Qt.Key_Return);
            verify(error.visible && field.activeFocus);
            compareDate(calendar.selectedDate, 2024, 1, 28);
            field.text = "2028. 2. 29.";
            verify(!error.visible);
            keyClick(Qt.Key_Return);
            tryVerify(() => !field.visible && selectedDay().activeFocus);
            compareDate(calendar.selectedDate, 2028, 1, 29);
            compare(calendar.monthAnchorDay, 29);
            keyClick(Qt.Key_C, Qt.ControlModifier);
            compare(Quickshell.clipboardText, "2028-02-29", "copy the date selected by direct navigation");
            keyClick(Qt.Key_Right);
            compareDate(calendar.selectedDate, 2028, 2, 1);
            month.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            field.text = "2099-12-31";
            keyClick(Qt.Key_Escape);
            verify(!field.visible && month.activeFocus);
            compareDate(calendar.selectedDate, 2028, 2, 1);
            keyClick(Qt.Key_Return);
            compare(field.text, "2028-03-01", "a cancelled draft does not persist");
            field.text = "2000-02-29";
            apply.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryVerify(() => selectedDay().activeFocus);
            compareDate(calendar.selectedDate, 2000, 1, 29);
        }
        function test_calendar_markers_and_civil_grid_are_independent() {
            calendar.select(new Date(2024, 1, 29, 12), true);
            tryVerify(() => selectedDay().activeFocus);
            const today = findChild(calendar, "calendarDay_" + (calendar.leadingDays + 27));
            const mark = findChild(today, "calendarTodayMark_" + today.index);
            verify(mark !== null && mark.visible && today.currentDay && !today.selected);
            verify(selectedDay().selected && !selectedDay().currentDay);
            verify(selectedDay().Accessible.checked);
            const seen = new Set();
            for (let index = 0; index < 42; ++index) {
                const cell = findChild(calendar, "calendarDay_" + index);
                verify(cell.iso && !seen.has(cell.iso));
                seen.add(cell.iso);
                compare(cell.contentItem.opacity, 1);
            }
            calendar.select(calendar.dateAtNoon(1, 0, 1), false);
            for (let index = 0; index < calendar.leadingDays; ++index) {
                const cell = findChild(calendar, "calendarDay_" + index);
                compare(cell.contentItem.text, "");
                verify(!cell.enabled && cell.Accessible.ignored);
            }
            calendar.select(calendar.dateAtNoon(9999, 11, 31), false);
            for (let index = calendar.selectedIndex + 1; index < 42; ++index) {
                const cell = findChild(calendar, "calendarDay_" + index);
                compare(cell.contentItem.text, "");
                verify(!cell.enabled);
            }
        }
        function test_goal_crystal_and_today_survive_clock_ticks_independently() {
            config.ddayDate = "2024-02-28";
            calendar.select(new Date(2024, 1, 29, 12), true);
            const today = findChild(calendar, "calendarDay_" + (calendar.leadingDays + 27));
            const goal = findChild(today, "calendarGoalDot_" + today.index);
            const underline = findChild(today, "calendarTodayMark_" + today.index);
            verify(goal && underline && goal.visible && underline.visible);
            compare(goal.rotation, 45);
            compare(calendar.todayIso, "2024-02-28");
            calendar.today = new Date(2024, 1, 28, 23, 59);
            compare(calendar.todayIso, "2024-02-28");
            verify(goal.visible && underline.visible);
            calendar.today = new Date(2024, 1, 29, 0, 1);
            compare(calendar.todayIso, "2024-02-29");
            verify(goal.visible && !underline.visible);
            verify(selectedDay().currentDay && !selectedDay().goalDay);
            verify(selectedDay().Accessible.checked);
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
        function test_calendar_month_navigation_remembers_original_day() {
            calendar.select(new Date(2024, 0, 31, 12), false);
            const next = findChild(calendar, "calendarNext");
            const previous = findChild(calendar, "calendarPrevious");
            mouseClick(next);
            compareDate(calendar.selectedDate, 2024, 1, 29);
            mouseClick(next);
            compareDate(calendar.selectedDate, 2024, 2, 31);
            mouseClick(previous);
            compareDate(calendar.selectedDate, 2024, 1, 29);
            mouseClick(previous);
            compareDate(calendar.selectedDate, 2024, 0, 31);
            calendar.select(new Date(2023, 0, 30, 12), false);
            mouseClick(next);
            compareDate(calendar.selectedDate, 2023, 1, 28);
            mouseClick(next);
            compareDate(calendar.selectedDate, 2023, 2, 30);
        }
        function test_calendar_keyboard_year_navigation_and_new_day_reset_anchor() {
            calendar.select(new Date(2024, 1, 29, 12), true);
            wait(20);
            for (let i = 0; i < 4; ++i) {
                keyClick(Qt.Key_PageDown, Qt.ShiftModifier);
                wait(20);
                compareDate(calendar.selectedDate, 2025 + i, 1, i === 3 ? 29 : 28);
            }
            verify(selectedDay().activeFocus);
            keyClick(Qt.Key_PageUp, Qt.ShiftModifier);
            wait(20);
            compareDate(calendar.selectedDate, 2027, 1, 28);
            keyClick(Qt.Key_Left);
            wait(20);
            compareDate(calendar.selectedDate, 2027, 1, 27);
            keyClick(Qt.Key_PageDown, Qt.ShiftModifier);
            wait(20);
            compareDate(calendar.selectedDate, 2028, 1, 27);
            calendar.select(new Date(2024, 0, 31, 12), false);
            calendar.moveMonth(1, false);
            // An explicit tap on the clamped day establishes a new anchor.
            mouseClick(selectedDay());
            calendar.moveMonth(1, false);
            compareDate(calendar.selectedDate, 2024, 2, 29);
            calendar.showToday();
            calendar.moveMonth(1, false);
            compareDate(calendar.selectedDate, 2024, 2, 28);
        }
        function test_calendar_keyboard_month_boundaries_and_modifier_isolation() {
            config.calendarWeekStart = "monday";
            calendar.select(new Date(2024, 1, 14, 12), true);
            tryVerify(() => selectedDay().activeFocus);
            keyClick(Qt.Key_End, Qt.ControlModifier);
            compareDate(calendar.selectedDate, 2024, 1, 29);
            compare(calendar.monthAnchorDay, 29);
            tryVerify(() => selectedDay().activeFocus);
            keyClick(Qt.Key_Home, Qt.ControlModifier);
            compareDate(calendar.selectedDate, 2024, 1, 1);
            compare(calendar.monthAnchorDay, 1);
            tryVerify(() => selectedDay().activeFocus);
            keyClick(Qt.Key_PageDown);
            compareDate(calendar.selectedDate, 2024, 2, 1);
            tryVerify(() => selectedDay().activeFocus);
            keyClick(Qt.Key_End, Qt.ControlModifier);
            compareDate(calendar.selectedDate, 2024, 2, 31);
            tryVerify(() => selectedDay().activeFocus);
            keyClick(Qt.Key_PageDown, Qt.ShiftModifier);
            compareDate(calendar.selectedDate, 2025, 2, 31);
            tryVerify(() => selectedDay().activeFocus);
            for (const combination of [
                [Qt.Key_Left, Qt.AltModifier], [Qt.Key_Right, Qt.ControlModifier],
                [Qt.Key_Home, Qt.ControlModifier | Qt.ShiftModifier],
                [Qt.Key_PageUp, Qt.MetaModifier]
            ]) {
                const event = {key: combination[0], modifiers: combination[1], accepted: true};
                calendar.handleDateKey(event);
                verify(!event.accepted);
                compareDate(calendar.selectedDate, 2025, 2, 31);
                compare(calendar.monthAnchorDay, 31);
            }
            calendar.select(calendar.dateAtNoon(9999, 11, 15), true);
            tryVerify(() => selectedDay().activeFocus);
            keyClick(Qt.Key_End, Qt.ControlModifier);
            compareDate(calendar.selectedDate, 9999, 11, 31);
            tryVerify(() => selectedDay().activeFocus);
            calendar.select(calendar.dateAtNoon(1, 0, 15), true);
            tryVerify(() => selectedDay().activeFocus);
            keyClick(Qt.Key_Home, Qt.ControlModifier);
            compareDate(calendar.selectedDate, 1, 0, 1);
            tryVerify(() => selectedDay().activeFocus);
            keyClick(Qt.Key_C, Qt.ControlModifier);
            compare(Quickshell.clipboardText, "0001-01-01");
        }
        function test_calendar_invalid_navigation_keeps_selection_and_anchor() {
            calendar.select(calendar.dateAtNoon(9999, 10, 30), false);
            verify(calendar.moveMonth(1, false));
            compareDate(calendar.selectedDate, 9999, 11, 30);
            verify(!calendar.moveMonth(1, false));
            verify(!calendar.moveMonth(NaN, false));
            verify(!calendar.moveMonth(0.5, false));
            compareDate(calendar.selectedDate, 9999, 11, 30);
            compare(calendar.monthAnchorDay, 30);
            verify(calendar.moveMonth(-1, false));
            compareDate(calendar.selectedDate, 9999, 10, 30);
            calendar.select(calendar.dateAtNoon(1, 0, 31), false);
            verify(!calendar.moveMonth(-1, false));
            verify(calendar.moveMonth(1, false));
            compareDate(calendar.selectedDate, 1, 1, 28);
            verify(calendar.moveMonth(-1, false));
            compareDate(calendar.selectedDate, 1, 0, 31);
        }
        function test_calendar_iso_week_readout_across_year_and_week_start() {
            calendar.select(new Date(2027, 0, 3, 12), true);
            const label = findChild(calendar, "calendarIsoWeek");
            verify(label.visible);
            compare(label.text, "ISO 주차 · 2026-W53");
            config.calendarWeekStart = "sunday";
            compare(label.text, "ISO 주차 · 2026-W53");
            tryVerify(() => selectedDay().activeFocus);
            keyClick(Qt.Key_Right);
            tryCompare(label, "text", "ISO 주차 · 2027-W01");
            calendar.select(new Date(2018, 11, 31, 12), false);
            compare(label.text, "ISO 주차 · 2019-W01");
            calendar.showToday();
            verify(!label.visible);
        }

        function test_calendar_locale_and_week_start_override() {
            compare(calendar.firstWeekday, 1, "British locale starts Monday");
            compare(findChild(calendar, "calendarSelectedDate").text, Qt.locale("ko_KR").toString(new Date(2024, 1, 28, 12), Qt.locale("ko_KR").dateFormat(Locale.LongFormat)),
                    "a calendar date never exposes the internal noon time");
            verify(findChild(calendar, "calendarSelectedDate").text.indexOf("12:00") < 0);
            calendar.locale = Qt.locale("en_US");
            compare(calendar.firstWeekday, 0, "US locale starts Sunday");
            config.calendarWeekStart = "monday";
            compare(calendar.firstWeekday, 1);
            calendar.select(new Date(2024, 8, 1, 12), false);
            compareDate(calendar.firstCell, 2024, 7, 26);
            config.calendarWeekStart = "sunday";
            compareDate(calendar.firstCell, 2024, 8, 1);
        }
        function test_calendar_names_match_the_korean_clock_on_any_system_locale() {
            // The clock card and top bar always write dates in Korean. With an
            // English (or any) system locale the calendar must not switch language.
            for (const name of ["en_US", "de_DE", "ko_KR"]) {
                calendar.locale = Qt.locale(name);
                verify(findChild(calendar, "calendarMonth").text.indexOf("2월") >= 0, name + ": " + findChild(calendar, "calendarMonth").text);
                verify(findChild(calendar, "calendarSelectedDate").text.indexOf("수요일") >= 0, name);
            }
            calendar.locale = Qt.locale("en_US");
            compare(calendar.firstWeekday, 0, "the week still starts as the system locale says");
            calendar.locale = Qt.locale("en_GB");
        }
        function test_calendar_keyboard_reveals_full_44px_dates_at_300px_width() {
            config.calendarWeekStart = "monday";
            calendar.select(new Date(2024, 8, 2, 12), true);
            wait(20);
            for (let index = 0; index < 42; index++) {
                const day = findChild(calendar, "calendarDay_" + index);
                verify(day.width >= 44 && day.height >= 48, "every date remains a 44px touch target");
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
        function test_calendar_mirrored_arrow_tracks_the_displayed_neighbor() {
            const oldWidth = calendarScroll.width;
            try {
                calendarScroll.width = 190;
                calendar.LayoutMirroring.enabled = true;
                calendar.LayoutMirroring.childrenInherit = true;
                calendar.select(new Date(2024, 1, 14, 12), true);
                tryVerify(() => calendar.mirroredDays && selectedDay().activeFocus);
                const prior = selectedDay().x;
                keyClick(Qt.Key_Left);
                compareDate(calendar.selectedDate, 2024, 1, 15);
                tryVerify(() => selectedDay().x < prior);
                const grid = calendar.gridViewport;
                tryVerify(() => {
                    const day = selectedDay();
                    const p = day.mapToItem(grid, 0, 0);
                    return p.x >= -1 && p.x + day.width <= grid.width + 1;
                });
                keyClick(Qt.Key_Right);
                compareDate(calendar.selectedDate, 2024, 1, 14);
                keyClick(Qt.Key_Down);
                compareDate(calendar.selectedDate, 2024, 1, 21);
            } finally {
                calendar.LayoutMirroring.enabled = false;
                calendar.LayoutMirroring.childrenInherit = false;
                calendarScroll.width = oldWidth;
            }
        }
        function test_calendar_actions_reflow_with_live_text_scale() {
            const oldWidth = calendarScroll.width;
            const oldScale = config.textScale;
            try {
                calendarScroll.width = 330;
                calendar.select(new Date(2024, 1, 29, 12), false);
                const row = findChild(calendar, "calendarSelectionRow");
                const today = findChild(calendar, "calendarToday");
                const copy = findChild(calendar, "calendarCopyDate");
                tryVerify(() => row.visible && row.columns === 3);
                copy.forceActiveFocus(Qt.TabFocusReason);
                for (const scale of [1.3,1.5,2.0]) {
                    config.textScale=scale;
                    for (const width of [180,240,330,180]) {
                        calendarScroll.width=width;
                        tryVerify(()=>Math.abs(calendar.width-calendarScroll.availableWidth)<1
                            && Math.abs(row.width-calendar.width)<1
                            && Math.abs(row.height-row.implicitHeight)<1);
                        // Wait for the outer parent to grant the new dimensions;
                        // the inner action slots must already fit those dimensions.
                        for (const mirrored of [false,true]) {
                            calendar.LayoutMirroring.enabled=mirrored;
                            calendar.LayoutMirroring.childrenInherit=mirrored;
                            for (const button of [today,copy]) {
                                verify(button.width>=48 && button.height>=48);
                                const p=button.mapToItem(row,0,0);
                                verify(p.x>=-1 && p.x+button.width<=row.width+1);
                                verify(p.y>=-1 && p.y+button.height<=row.height+1);
                            }
                            verify(copy.activeFocus);
                        }
                    }
                }
            } finally {
                calendar.LayoutMirroring.enabled=false;
                calendar.LayoutMirroring.childrenInherit=false;
                config.textScale = oldScale;
                calendarScroll.width = oldWidth;
            }
        }
        function test_calendar_deferred_reveal_does_not_steal_new_focus() {
            const month = findChild(calendar, "calendarMonth");
            const field = findChild(calendar, "calendarJumpDate");
            verify(calendar.select(new Date(2024, 8, 2, 12), true));
            month.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            verify(month.activeFocus, "a queued selection reveal must not pull focus back");
            calendar.gridViewport.forceActiveFocus(Qt.TabFocusReason);
            calendar.openJump();
            tryVerify(() => field.activeFocus);
            field.text = "2028-02-";
            wait(20);
            verify(field.activeFocus, "queued grid focus must not interrupt date entry");
            compare(field.text, "2028-02-");
            calendar.closeJump(true);
            selectedDay().forceActiveFocus(Qt.TabFocusReason);
            config.calendarWeekStart = config.calendarWeekStart === "monday" ? "sunday" : "monday";
            calendar.openJump();
            field.text = "2028-02-29";
            wait(20);
            verify(field.activeFocus, "week-start relayout must not interrupt input");
            keyClick(Qt.Key_Return);
            tryVerify(() => selectedDay().activeFocus);
            compareDate(calendar.selectedDate, 2028, 1, 29);
        }

        function test_calendar_fits_a_control_centre_week_and_offers_today_only_when_away() {
            calendarScroll.width = 330;
            wait(20);
            verify(calendar.width <= 330);
            compare(calendar.gridViewport.contentWidth, calendar.gridViewport.width, "a 330px panel shows the whole week");
            calendar.showToday();
            wait(20);
            compare(findChild(calendar, "calendarSelectionRow").visible, false, "today needs no extra label or button");
            calendar.moveMonth(1, false);
            wait(20);
            compare(findChild(calendar, "calendarSelectionRow").visible, true);
            compare(findChild(calendar, "calendarToday").visible, true);
            calendarScroll.width = 300;
        }
        function test_calendar_relative_day_and_copy_after_selection() {
            compare(findChild(calendar, "calendarSelectionRow").visible, false);
            verify(calendar.select(new Date(2024, 2, 1, 12), true));
            wait(20);
            const relative = findChild(calendar, "calendarRelativeDay");
            const copy = findChild(calendar, "calendarCopyDate");
            compare(relative.text, "2일 후");
            verify(copy.visible && copy.enabled);
            verify(copy.width >= 48 && copy.height >= 48);
            keyClick(Qt.Key_C, Qt.ControlModifier);
            compare(Quickshell.clipboardText, "2024-03-01");
            verify(findChild(calendar, "calendarCopyStatus").text.includes("2024-03-01"));
            calendar.today = new Date(2024, 2, 2, 0);
            compare(relative.text, "1일 전");
            calendar.select(new Date(2024, 1, 29, 12), false);
            compare(findChild(calendar, "calendarCopyStatus").text, "");
            copy.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText, "2024-02-29");
            calendar.showToday();
            compare(findChild(calendar, "calendarSelectionRow").visible, false);
        }
        function test_calendar_action_targets_survive_hidden_resize_without_polish() {
            const oldWidth = calendarScroll.width;
            const oldScale = config.textScale;
            const oldMirror = calendar.LayoutMirroring.enabled;
            try {
                for (const mirrored of [false, true]) {
                    calendar.LayoutMirroring.enabled = mirrored;
                    calendar.LayoutMirroring.childrenInherit = true;
                    for (const scale of [1, 1.5, 2]) {
                        config.textScale = scale;
                        for (const width of [330, 180, 240]) {
                            calendar.showToday();
                            calendarScroll.width = width;
                            tryVerify(() => Math.abs(calendar.width-calendarScroll.availableWidth)<1);
                            const row = findChild(calendar, "calendarSelectionRow");
                            const today = findChild(calendar, "calendarToday");
                            const copy = findChild(calendar, "calendarCopyDate");
                            verify(!row.visible);
                            // The hidden layout child has not been allocated the
                            // new width. The action plan must already use it.
                            verify(Math.abs(row.slots.readingWidth - calendar.width) < 1
                                || row.slots.columns === 3);
                            verify(calendar.moveMonth(1, false));
                            verify(today.visible && copy.visible);
                            verify(today.width >= 48 && today.height >= 48);
                            verify(copy.width >= 48 && copy.height >= 48);
                            verify(today.x >= 0 && today.x + today.width <= calendar.width+1);
                            verify(copy.x >= 0 && copy.x + copy.width <= calendar.width+1);
                            tryVerify(() => Math.abs(row.width-calendar.width)<1);
                            verify(Math.abs(today.width-row.slots.todayWidth)<1);
                            today.forceActiveFocus(Qt.TabFocusReason);
                            keyClick(Qt.Key_Return);
                            verify(calendar.followingToday);
                            verify(!row.visible);
                        }
                    }
                }
            } finally {
                calendar.LayoutMirroring.enabled = oldMirror;
                calendar.LayoutMirroring.childrenInherit = oldMirror;
                config.textScale = oldScale;
                calendarScroll.width = oldWidth;
                calendar.showToday();
            }
        }
        function test_calendar_copy_today_and_narrow_layout() {
            const width = calendarScroll.width;
            try {
                calendarScroll.width = 190;
                calendar.select(calendar.today, true);
                const copy = findChild(calendar, "calendarCopyDate");
                const today = findChild(calendar, "calendarToday");
                const relative = findChild(calendar, "calendarRelativeDay");
                compare(relative.text, "오늘");
                tryVerify(() => copy.visible && copy.width >= 48 && copy.height >= 48
                    && today.width >= 48 && today.height >= 48
                    && copy.mapToItem(calendar, 0, 0).y > relative.mapToItem(calendar, 0, 0).y);
                mouseClick(copy);
                compare(Quickshell.clipboardText, "2024-02-28");
                mouseClick(today);
                compare(findChild(calendar, "calendarSelectionRow").visible, false);
            } finally {
                calendarScroll.width = width;
            }
        }
        function test_calendar_clock_ticks_do_not_reselect_or_scroll_same_day() {
            const spy = createTemporaryObject(selectionSpy, root);
            verify(spy.valid);
            const oldWidth = calendarScroll.width;
            try {
                calendarScroll.width = 190;
                calendar.showToday();
                wait(20);
                const dates = calendar.gridViewport;
                const end = dates.contentWidth - dates.width;
                verify(end > selectedDay().x);
                dates.contentX = end;
                spy.clear();
                calendar.today = new Date(2024, 1, 28, 12, 1);
                wait(20);
                compare(spy.count, 0);
                compareDate(calendar.selectedDate, 2024, 1, 28);
                compare(dates.contentX, end);
                verify(calendar.followingToday);
                calendar.today = new Date(2024, 1, 29, 0);
                tryCompare(spy, "count", 1);
                compareDate(calendar.selectedDate, 2024, 1, 29);
                calendar.today = new Date(2024, 1, 29, 0, 1);
                wait(20);
                compare(spy.count, 1);
            } finally {
                calendarScroll.width = oldWidth;
            }
        }
        function test_calendar_today_button_restores_keyboard_to_selected_date() {
            calendar.moveMonth(1, false);
            wait(20);
            const todayButton = findChild(calendar, "calendarToday");
            verify(todayButton.visible);
            todayButton.forceActiveFocus(Qt.TabFocusReason);
            verify(todayButton.activeFocus);
            keyClick(Qt.Key_Return);
            compareDate(calendar.selectedDate, 2024, 1, 28);
            verify(!todayButton.visible);
            tryVerify(() => selectedDay().activeFocus);
            keyClick(Qt.Key_Right);
            compareDate(calendar.selectedDate, 2024, 1, 29);
            tryVerify(() => selectedDay().activeFocus);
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
        function test_task_search_preserves_draft_filter_and_visible_keyboard_target() {
            root.panel = "tasks";
            config.applyOptions(config.normalized({animationsEnabled:false,tasksShowCompleted:true,tasks:[
                {id:"a",text:"Blender 캐릭터 리깅",done:false},
                {id:"b",text:"메일 답장",done:false},
                {id:"c",text:"캐릭터 BLENDER 텍스처",done:false},
                {id:"d",text:"Blender 렌더링",done:true}
            ]}));
            entry.text = "작성 중인 새 할 일";
            wait(20);
            const toggle = findChild(tasks,"taskSearchToggle");
            const field = findChild(tasks,"taskSearch");
            const clear = findChild(tasks,"taskSearchClear");
            const bulk = findChild(tasks,"taskClearConfirmation");
            verify(toggle.visible && toggle.height >= 48);
            mouseClick(toggle);
            tryCompare(field,"activeFocus",true);
            verify(clear.width >= 48 && clear.height >= 48);
            field.text = "blender 캐릭터";
            tryCompare(tasks,"searching",true);
            compare(tasks.shownItems.map(item=>item.id).join(","),"a,c");
            verify(!bulk.visible);
            compare(entry.text,"작성 중인 새 할 일");
            compare(store.writeCount,0);
            keyClick(Qt.Key_Down);
            tryVerify(() => findChild(tasks,"taskToggle_a").activeFocus);
            keyClick(Qt.Key_Delete);
            finishWrites();
            tryVerify(() => findChild(tasks,"taskToggle_c").activeFocus);
            compare(tasks.state.items.map(item=>item.id).join(","),"b,c,d");
            field.forceActiveFocus(Qt.TabFocusReason);
            field.text = "없는 단어";
            tryVerify(() => findChild(tasks,"tasksEmpty").text.includes("일치하는"));
            keyClick(Qt.Key_Escape);
            compare(field.text,"");
            verify(tasks.searchOpen);
            field.text = "Blender";
            compare(tasks.shownItems.length,2);
            verify(config.setOption("tasksShowCompleted",false));
            finishWrites();
            compare(tasks.shownItems.map(item=>item.id).join(","),"c");
            field.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            keyClick(Qt.Key_Escape);
            tryCompare(tasks,"searchOpen",false);
            verify(tasks.taskSearchIndex === null);
            verify(toggle.activeFocus);
            compare(entry.text,"작성 중인 새 할 일");
            tasks.rowLimit = 2;
            tryCompare(toggle,"visible",false);
            tasks.rowLimit = 0;
        }
        function test_task_search_index_refreshes_after_rename_delete_and_undo() {
            config.applyOptions(config.normalized({animationsEnabled:false, tasksShowCompleted:true,
                tasks:[{id:"a",text:"한글 렌더링",done:false},
                    {id:"b",text:"한글 모델링",done:false},{id:"c",text:"다른 작업",done:false}]}));
            root.panel = "tasks";
            tasks.openSearch();
            const field = findChild(tasks, "taskSearch");
            verify(!!field, "Object exists");
            field.text = "한글";
            field.text = "ㅎㄱ";
            compare(tasks.shownItems.map(item => item.id).join(","), "a,b");
            const firstIndex = tasks.taskSearchIndex;
            verify(firstIndex.records !== null);
            verify(firstScreen.rename("a", "한글 렌더링", "영문 렌더링"));
            finishWrites();
            compare(tasks.shownItems.map(item => item.id).join(","), "b");
            verify(tasks.taskSearchIndex !== firstIndex);
            field.text = "모델링";
            field.text = "ㅎㄱ";
            verify(tasks.taskSearchIndex.records !== null);
            tasks.changeTask("b", true);
            finishWrites();
            tryCompare(tasks, "canUndo", true);
            compare(tasks.shownItems.length, 0);
            compare(tasks.undoItem.id, "b");
            tasks.undoRemove(tasks.undoIntent());
            finishWrites();
            tryCompare(tasks, "pendingUndo", "");
            compare(tasks.shownItems.map(item => item.id).join(","), "b");
            compare(config.tasks.map(item => item.id).join(","), "a,b,c");
            compare(config.tasks[0].text, "영문 렌더링");
            compare(tasks.undoStack.length, 0);
            tasks.closeSearch(false);
            compare(tasks.taskSearchIndex, null);
        }
        function test_task_pressed_actions_do_not_mutate_newer_rows() {
            config.applyOptions(config.normalized({animationsEnabled:false,tasksShowCompleted:true,
                tasks:[{id:"a",text:"첫째",done:false},{id:"b",text:"둘째",done:false}]}));
            root.panel = "tasks";
            wait(20);
            const toggle=findChild(tasks,"taskToggle_a");
            const remove=findChild(tasks,"taskDelete_a");
            const edit=findChild(tasks,"taskEdit_a");
            mousePress(toggle);
            verify(firstScreen.toggle("a"));
            finishWrites();
            compare(toggle.Accessible.checked,true);
            mouseRelease(toggle);
            compare(tasks.state.items[0].done,true,"stale toggle must not reopen the task");
            verify(!config.optionsSaving);
            mousePress(remove);
            verify(firstScreen.rename("a","첫째","새 제목"));
            finishWrites();
            mouseRelease(remove);
            compare(tasks.state.items.length,2);
            compare(tasks.state.items[0].text,"새 제목");
            compare(tasks.undoStack.length,0);
            verify(!config.optionsSaving);
            mousePress(edit);
            verify(firstScreen.rename("a","새 제목","다시 수정"));
            finishWrites();
            mouseRelease(edit);
            compare(tasks.editId,"");
            mouseClick(edit);
            compare(tasks.editId,"a");
            compare(entry.text,"다시 수정");
            tasks.finishEdit(false,"");
            mouseClick(toggle);
            finishWrites();
            compare(config.tasks[0].done,false);
        }
        function test_task_rows_survive_changes_from_another_screen() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id: "a", text: "첫째", done: false}, {id: "b", text: "둘째", done: false}]}));
            root.panel = "tasks";
            tryVerify(() => {
                const row = findChild(tasks, "taskToggle_b");
                return row && row.visible && row.width >= 48;
            });
            const first = findChild(tasks, "taskToggle_a");
            const second = findChild(tasks, "taskToggle_b");
            const edit = findChild(tasks, "taskEdit_b");
            verify(first && second && edit);
            second.forceActiveFocus(Qt.TabFocusReason);
            verify(second.activeFocus);
            verify(secondScreen.rename("a", "첫째", "수정한 첫째"));
            compare(findChild(tasks, "taskToggle_a"), first);
            compare(findChild(tasks, "taskToggle_b"), second);
            compare(first.Accessible.name, "수정한 첫째");
            verify(second.activeFocus);
            verify(secondScreen.toggle("b"));
            compare(second.Accessible.checked, true);
            verify(second.activeFocus);
            const added = secondScreen.add("새 할 일");
            verify(added);
            finishWrites();
            compare(findChild(tasks, "taskToggle_b"), second);
            compare(findChild(tasks, "taskEdit_b"), edit);
            verify(second.activeFocus);
            // Removing a different task must not recreate or refocus b.
            verify(secondScreen.remove("a"));
            finishWrites();
            tryVerify(() => findChild(tasks, "taskToggle_a") === null);
            compare(findChild(tasks, "taskToggle_b"), second);
            verify(second.activeFocus);
            keyClick(Qt.Key_Down);
            tryVerify(() => findChild(tasks, "taskToggle_" + added).activeFocus);
            keyClick(Qt.Key_Up);
            verify(second.activeFocus);
            keyClick(Qt.Key_Space);
            finishWrites();
            compare(second.Accessible.checked, false);
            verify(second.activeFocus);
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
        function test_task_reorder_persists_and_rejects_stale_neighbour() {
            const a = firstScreen.add("첫째");
            const b = secondScreen.add("둘째");
            const c = firstScreen.add("셋째");
            verify(secondScreen.toggle(b));
            verify(firstScreen.moveTask(c, -1, b));
            verify(!secondScreen.moveTask(c, -1, b));
            verify(secondScreen.rename(b, "둘째", "수정한 둘째"));
            finishWrites();
            compare(config.tasks.map(item => item.id).join(","), [a,c,b].join(","));
            compare(config.tasks[2].text, "수정한 둘째");
            verify(config.tasks[2].done);
            config.applyOptions(config.normalized(JSON.parse(store.persistedText)));
            compare(firstScreen.items.map(item => item.id).join(","), [a,c,b].join(","));
        }
        function test_task_reorder_controls_save_focus_failure_and_filters() {
            config.applyOptions(config.normalized({animationsEnabled:false,tasksShowCompleted:true,tasks:[
                {id:"a",text:"첫째",done:false},{id:"b",text:"둘째",done:true},{id:"c",text:"셋째",done:false}
            ]}));
            root.panel = "tasks";
            entry.text = "작성 중";
            wait(20);
            const toggle = findChild(tasks,"taskOrderToggle");
            verify(toggle && toggle.visible && toggle.height >= 48);
            mouseClick(toggle);
            tryCompare(tasks,"ordering",true);
            const row = findChild(tasks,"taskToggle_c");
            verify(!!row);
            const up = findChild(tasks,"taskMoveUp_c");
            verify(up && up.visible && up.enabled && up.width >= 48 && up.height >= 48);
            verify(!findChild(tasks,"taskMoveUp_a").enabled);
            verify(!findChild(tasks,"taskMoveDown_c").enabled);
            verify(!findChild(tasks,"taskEdit_c").visible);
            mouseClick(up);
            tryCompare(findChild(tasks,"tasksStatus"),"text","저장 중…");
            compare(config.tasks.map(item=>item.id).join(","),"a,b,c");
            finishWrites();
            tryCompare(findChild(tasks,"tasksStatus"),"text","할 일 순서를 저장했습니다.");
            compare(config.tasks.map(item=>item.id).join(","),"a,c,b");
            tryVerify(() => findChild(tasks,"taskToggle_c").activeFocus);
            compare(findChild(tasks,"taskToggle_c"),row,"keyed row survives the move");
            keyClick(Qt.Key_Up,Qt.ControlModifier);
            compare(tasks.state.items.map(item=>item.id).join(","),"c,a,b");
            store.failSave();
            tryVerify(() => tasks.pendingMove === null);
            compare(config.tasks.map(item=>item.id).join(","),"a,c,b");
            verify(findChild(tasks,"tasksStatus").text.includes("저장하지 못"));
            compare(entry.text,"작성 중");
            findChild(tasks,"taskToggle_c").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            tryCompare(tasks,"ordering",false);
            verify(toggle.activeFocus);
            verify(config.setOption("tasksShowCompleted",false));
            finishWrites();
            tryCompare(toggle,"visible",false);
            verify(config.setOption("tasksShowCompleted",true));
            finishWrites();
            mouseClick(toggle);
            tryCompare(tasks,"ordering",true);
            mouseClick(findChild(tasks,"taskSearchToggle"));
            tryCompare(tasks,"ordering",false);
            tryCompare(tasks,"searchOpen",true);
        }
        function test_task_rename_preserves_identity_order_and_latest_completion() {
            const a = firstScreen.add("첫째");
            const b = secondScreen.add("둘째");
            verify(firstScreen.rename(a, "첫째", "  수정한 할 일  "));
            verify(secondScreen.toggle(a));
            verify(!secondScreen.rename(a, "첫째", "오래된 초안"));
            compare(firstScreen.items[0].text, "수정한 할 일");
            compare(firstScreen.items[0].done, true);
            compare(firstScreen.items[1].id, b);
            finishWrites();
            compare(config.tasks[0].id, a);
            compare(config.tasks[0].text, "수정한 할 일");
            compare(config.tasks[0].done, true);
            const writes = store.writeCount;
            verify(firstScreen.rename(a, "수정한 할 일", "수정한 할 일"));
            verify(!firstScreen.rename(a, "수정한 할 일", "  "));
            verify(!firstScreen.rename(a, "수정한 할 일", "x".repeat(161)));
            verify(!firstScreen.rename("missing", "원래", "수정"));
            compare(store.writeCount, writes);
            config.settingsWritable = false;
            verify(!firstScreen.rename(a, "수정한 할 일", "읽기 전용"));
        }
        function test_task_edit_preserves_add_draft_and_saves_in_place() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id: "a", text: "첫째", done: true}, {id: "b", text: "둘째", done: false}]}));
            root.panel = "tasks";
            tryVerify(() => {
                const edit = findChild(tasks, "taskEdit_a");
                return edit && edit.visible && edit.width >= 48 && edit.height >= 48;
            });
            entry.text = "아직 추가하지 않은 할 일";
            findChild(tasks, "taskEdit_a").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(tasks.editId, "a");
            compare(entry.text, "첫째");
            verify(entry.activeFocus);
            entry.text = "고친 첫째";
            keyClick(Qt.Key_Return);
            compare(config.tasks[0].text, "첫째");
            compare(entry.readOnly, true);
            compare(entry.text, "고친 첫째");
            compare(findChild(tasks, "tasksStatus").text, "저장 중…");
            finishWrites();
            tryCompare(tasks, "editId", "");
            compare(config.tasks[0].text, "고친 첫째");
            compare(config.tasks[0].id, "a");
            compare(config.tasks[0].done, true);
            compare(config.tasks[1].id, "b");
            compare(entry.text, "아직 추가하지 않은 할 일");
            compare(findChild(tasks, "tasksStatus").text, "할 일을 수정했습니다.");
            tryVerify(() => findChild(tasks, "taskEdit_a").activeFocus);
            keyClick(Qt.Key_Return);
            entry.text = "취소할 내용";
            keyClick(Qt.Key_Escape);
            compare(tasks.editId, "");
            compare(config.tasks[0].text, "고친 첫째");
            compare(entry.text, "아직 추가하지 않은 할 일");
        }
        function test_task_edit_failure_keeps_draft_and_allows_retry() {
            config.applyOptions(config.normalized({animationsEnabled: false,
                tasks: [{id: "a", text: "첫째", done: false}]}));
            root.panel = "tasks";
            tryVerify(() => {
                const edit = findChild(tasks, "taskEdit_a");
                return edit && edit.visible && edit.width >= 48 && edit.height >= 48;
            });
            mouseClick(findChild(tasks, "taskEdit_a"));
            entry.text = "보관할 수정 초안";
            keyClick(Qt.Key_Return);
            compare(entry.readOnly, true);
            store.failSave();
            compare(tasks.editId, "a");
            compare(tasks.pendingEditText, "");
            compare(entry.text, "보관할 수정 초안");
            compare(entry.readOnly, false);
            compare(config.tasks[0].text, "첫째");
            verify(tasks.submissionMessage.indexOf("저장하지 못했습니다") >= 0);
            keyClick(Qt.Key_Return);
            finishWrites();
            tryCompare(tasks, "editId", "");
            compare(config.tasks[0].text, "보관할 수정 초안");
        }
        function test_task_edit_conflict_does_not_overwrite_other_screen() {
            config.applyOptions(config.normalized({animationsEnabled: false,
                tasks: [{id: "a", text: "첫째", done: false}]}));
            root.panel = "tasks";
            tryVerify(() => {
                const edit = findChild(tasks, "taskEdit_a");
                return edit && edit.visible && edit.width >= 48 && edit.height >= 48;
            });
            mouseClick(findChild(tasks, "taskEdit_a"));
            entry.text = "내 초안";
            verify(secondScreen.rename("a", "첫째", "다른 화면 수정"));
            finishWrites();
            entry.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(entry.text, "내 초안");
            compare(tasks.editId, "a");
            compare(config.tasks[0].text, "다른 화면 수정");
            verify(tasks.state.message.indexOf("다른 화면") >= 0);
            keyClick(Qt.Key_Escape);
            compare(tasks.editId, "");
        }
        function reopenTaskEditor(key) {
            const editor = createTemporaryObject(taskDraftFactory, root, {theme:config,draftKey:key});
            verify(editor !== null);
            return editor;
        }
        function test_task_page_draft_survives_recreation_without_saving_or_cross_output_leak() {
            let editor = reopenTaskEditor("DP-1");
            findChild(editor,"taskEntry").text = "아직 추가하지 않은 할 일";
            editor.destroy();
            wait(0);
            const other = reopenTaskEditor("HDMI-A-1");
            compare(findChild(other,"taskEntry").text,"");
            findChild(other,"taskEntry").text = "다른 화면";
            editor = reopenTaskEditor("DP-1");
            compare(findChild(editor,"taskEntry").text,"아직 추가하지 않은 할 일");
            compare(config.tasks.length,0);
            compare(store.writeCount,0);
            verify(!Object.prototype.hasOwnProperty.call(config.propertyOptions(),"taskEditorDrafts"));
            findChild(editor,"taskEntry").clear();
            editor.destroy();
            wait(0);
            editor = reopenTaskEditor("DP-1");
            compare(findChild(editor,"taskEntry").text,"");
            compare(findChild(other,"taskEntry").text,"다른 화면");
        }
        function test_task_pending_save_reconciles_after_editor_is_destroyed() {
            let editor = reopenTaskEditor("DP-1");
            findChild(editor,"taskEntry").text = "한 번만 추가";
            editor.submit();
            verify(editor.pendingAdd !== "");
            const id = editor.pendingAdd;
            editor.destroy();
            wait(0);
            finishWrites();
            editor = reopenTaskEditor("DP-1");
            compare(editor.pendingAdd,"");
            compare(findChild(editor,"taskEntry").text,"");
            compare(config.tasks.length,1);
            compare(config.tasks[0].id,id);
            findChild(editor,"taskEntry").text = "실패한 초안";
            editor.submit();
            verify(editor.pendingAdd !== "");
            editor.destroy();
            wait(0);
            store.failSave();
            editor = reopenTaskEditor("DP-1");
            compare(editor.pendingAdd,"");
            compare(findChild(editor,"taskEntry").text,"실패한 초안");
            compare(config.tasks.length,1);
            editor.submit();
            finishWrites();
            compare(config.tasks.length,2);
            compare(config.tasks[1].text,"실패한 초안");
        }
        function test_task_edit_draft_retains_original_identity_and_add_draft() {
            config.applyOptions(config.normalized({animationsEnabled:false,tasks:[{id:"a",text:"원래",done:false}]}));
            let editor = reopenTaskEditor("DP-1");
            findChild(editor,"taskEntry").text = "새 할 일 초안";
            editor.beginEdit("a");
            findChild(editor,"taskEntry").text = "수정 초안";
            editor.destroy();
            wait(0);
            verify(secondScreen.rename("a","원래","다른 화면 수정"));
            finishWrites();
            editor = reopenTaskEditor("DP-1");
            compare(editor.editId,"a");
            compare(findChild(editor,"taskEntry").text,"수정 초안");
            editor.submit();
            verify(editor.state.message.includes("다른 화면"));
            compare(config.tasks[0].text,"다른 화면 수정");
            editor.finishEdit(false,"");
            compare(findChild(editor,"taskEntry").text,"새 할 일 초안");
        }
        function test_task_editor_claim_rejects_stale_owner() {
            const first = config.claimTaskEditor("DP-1");
            verify(config.checkpointTaskEditor("DP-1",first.owner,{text:"first"}));
            const second = config.claimTaskEditor("DP-1");
            compare(second.draft.text,"first");
            verify(!config.checkpointTaskEditor("DP-1",first.owner,{text:"stale"}));
            verify(config.checkpointTaskEditor("DP-1",second.owner,null));
            compare(config.claimTaskEditor("DP-1").draft,null);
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
            // The queued task write starts on the next event-loop turn; wait
            // for it instead of assuming one wait(0) is enough (was flaky).
            tryVerify(() => config.pendingOptions !== null && config.pendingOptions.tasks.length === 1);
            compare(config.flavour, "Lavender");
            compare(entry.readOnly, true);
            store.failSave();
            compare(config.tasks.length, 0);
            compare(entry.text, "두 번째 쓰기의 할 일");
            compare(entry.readOnly, false);
        }
        function test_clear_completed_checks_snapshot_and_preserves_other_changes() {
            config.applyOptions(config.normalized({animationsEnabled: false,
                tasks: [{id:"a", text:"완료 하나", done:true}, {id:"b", text:"진행", done:false},
                        {id:"c", text:"완료 둘", done:true}]}));
            const snapshot = firstScreen.completedSnapshot();
            verify(secondScreen.rename("a", "완료 하나", "다른 내용"));
            verify(!firstScreen.clearCompleted(snapshot));
            compare(firstScreen.items.length, 3);
            const updated = firstScreen.completedSnapshot();
            verify(secondScreen.toggle("b"));
            verify(!firstScreen.clearCompleted(updated));
            verify(secondScreen.toggle("b"));
            verify(secondScreen.rename("b", "진행", "새 진행"));
            const added = secondScreen.add("새 할 일");
            verify(firstScreen.clearCompleted(updated));
            compare(firstScreen.items.map(item => item.id).join(","), "b," + added);
            compare(firstScreen.items[0].text, "새 진행");
            finishWrites();
            compare(config.tasks.length, 2);
            compare(config.tasks[0].done, false);
            verify(!firstScreen.clearCompleted(updated));
            verify(!firstScreen.clearCompleted([]));
        }
        function test_external_completed_change_preserves_task_draft_focus() {
            config.applyOptions(config.normalized({animationsEnabled:false, tasksShowCompleted:false,
                tasks:[{id:"a", text:"완료", done:true}, {id:"b", text:"진행", done:false}]}));
            root.panel = "tasks";
            const action = findChild(tasks, "taskClearCompleted");
            const bar = findChild(tasks, "taskClearConfirmation");
            tryVerify(() => action.visible && action.enabled);
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(bar.confirming);
            entry.forceActiveFocus(Qt.TabFocusReason);
            entry.text = "작성 중인 새 할 일";
            verify(secondScreen.toggle("b"));
            tryVerify(() => !bar.confirming);
            verify(entry.activeFocus);
            compare(entry.text, "작성 중인 새 할 일");
            compare(tasks.clearTarget.length, 0);
            bar.accept();
            compare(tasks.state.items.length, 2);
            finishWrites();
            compare(config.tasks.length, 2);
        }

        function test_last_completed_task_invalidation_restores_safe_input() {
            config.applyOptions(config.normalized({animationsEnabled:false, tasksShowCompleted:false,
                tasks:[{id:"a", text:"완료", done:true}, {id:"b", text:"진행", done:false}]}));
            root.panel = "tasks";
            const action = findChild(tasks, "taskClearCompleted");
            const bar = findChild(tasks, "taskClearConfirmation");
            tryVerify(() => action.visible && action.enabled);
            entry.text = "새 할 일 초안";
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(bar.confirming && bar.cancelButton.activeFocus);
            verify(secondScreen.toggle("a"));
            tryVerify(() => !bar.confirming && !action.enabled);
            tryVerify(() => entry.activeFocus);
            compare(entry.text, "새 할 일 초안");
            finishWrites();
            compare(config.tasks.length, 2);
        }

        function test_clear_completed_confirmation_and_failure_retry() {
            config.applyOptions(config.normalized({animationsEnabled:false, tasksShowCompleted:false,
                tasks:[{id:"a", text:"완료", done:true}, {id:"b", text:"진행", done:false}]}));
            root.panel = "tasks";
            const action = findChild(tasks, "taskClearCompleted");
            const bar = findChild(tasks, "taskClearConfirmation");
            tryVerify(() => action.visible && action.enabled && action.height >= 48);
            entry.text = "새 할 일 초안";
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(bar.confirming);
            verify(bar.cancelButton.activeFocus);
            keyClick(Qt.Key_Escape);
            verify(!bar.confirming);
            compare(config.tasks.length, 2);
            compare(action.activeFocus, true);
            keyClick(Qt.Key_Return);
            verify(secondScreen.toggle("b"));
            tryVerify(() => !bar.confirming);
            bar.accept();
            compare(tasks.state.items.length, 2);
            verify(secondScreen.toggle("b"));
            finishWrites();
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            bar.confirmButton.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(tasks.state.items.length, 1);
            compare(config.tasks.length, 2);
            verify(tasks.pendingClear.length > 0);
            store.failSave();
            tryCompare(tasks, "pendingClear", []);
            compare(config.tasks.length, 2);
            verify(tasks.submissionMessage.includes("저장하지 못했습니다"));
            compare(entry.text, "새 할 일 초안");
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            bar.confirmButton.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            finishWrites();
            tryCompare(tasks, "pendingClear", []);
            compare(config.tasks.length, 1);
            compare(config.tasks[0].id, "b");
            compare(entry.text, "새 할 일 초안");
            compare(tasks.submissionMessage, "완료한 할 일 1개를 정리했습니다.");
            verify(!action.visible);
        }
        function test_reopen_completed_reuses_checklist_and_checks_confirmation() {
            config.applyOptions(config.normalized({animationsEnabled:false,tasksShowCompleted:false,
                tasks:[{id:"a",text:"렌더",done:true},{id:"b",text:"진행",done:false},{id:"c",text:"검수",done:true}]}));
            root.panel = "tasks";
            entry.text = "입력 중인 할 일";
            const action = findChild(tasks,"taskReopenCompleted");
            const bar = findChild(tasks,"taskClearConfirmation");
            tryVerify(() => action.visible && action.enabled && action.width>=48 && action.height>=48);
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(bar.confirming);
            verify(bar.cancelButton.activeFocus);
            compare(bar.confirmText,"다시 진행");
            keyClick(Qt.Key_Escape);
            verify(!bar.confirming);
            compare(config.tasks.filter(item=>item.done).length,2);
            keyClick(Qt.Key_Return);
            verify(secondScreen.toggle("b"));
            tryVerify(() => !bar.confirming);
            bar.accept();
            compare(tasks.state.items.filter(item=>item.done).length,3);
            verify(secondScreen.toggle("b"));
            finishWrites();
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            bar.confirmButton.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(tasks.state.items.map(item=>item.id).join(","),"a,b,c");
            compare(tasks.state.items.filter(item=>item.done).length,0);
            compare(config.tasks.filter(item=>item.done).length,2);
            store.failSave();
            tryCompare(tasks,"pendingClear",[]);
            compare(config.tasks.filter(item=>item.done).length,2);
            verify(tasks.submissionMessage.includes("저장하지 못했습니다"));
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            bar.confirmButton.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            finishWrites();
            tryCompare(tasks,"pendingClear",[]);
            compare(config.tasks.map(item=>item.id).join(","),"a,b,c");
            compare(config.tasks.map(item=>item.text).join(","),"렌더,진행,검수");
            compare(config.tasks.filter(item=>item.done).length,0);
            compare(entry.text,"입력 중인 할 일");
            verify(!action.visible);
            verify(tasks.submissionMessage.includes("2개"));
            verify(findChild(tasks,"taskToggle_a").visible);
        }
        function test_clear_completed_not_available_on_desktop_card_or_read_only() {
            config.applyOptions(config.normalized({animationsEnabled:false,
                tasks:[{id:"a", text:"완료", done:true}]}));
            root.panel = "tasks";
            const action = findChild(tasks, "taskClearCompleted");
            tasks.rowLimit = 3;
            verify(!action.visible);
            tasks.rowLimit = 0;
            verify(action.visible);
            config.settingsWritable = false;
            verify(!action.enabled);
            verify(!tasks.state.clearCompleted(tasks.state.completedSnapshot()));
            compare(config.tasks.length, 1);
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
        function test_task_undo_reading_window_and_intent_are_owned_by_current_record() {
            config.applyOptions(config.normalized({animationsEnabled:false, tasksShowCompleted:true,
                tasks:[{id:"a",text:"첫째",done:false},{id:"b",text:"둘째",done:false},{id:"c",text:"셋째",done:false}]}));
            root.panel = "tasks";
            wait(20);
            tasks.changeTask("a",true);
            finishWrites();
            tryVerify(() => tasks.canUndo);
            const undo = findChild(tasks,"taskUndo");
            undo.forceActiveFocus(Qt.TabFocusReason);
            verify(tasks.undoHeld);
            tasks.expireUndo();
            compare(tasks.undoItem.id,"a");
            const old = tasks.undoIntent();
            tasks.changeTask("b",true);
            finishWrites();
            tryVerify(() => tasks.canUndo);
            compare(tasks.undoItem.id,"b");
            verify(!tasks.undoIntentValid(old));
            tasks.undoRemove(old);
            compare(config.tasks.map(item=>item.id).join(","),"c");
            undo.forceActiveFocus(Qt.TabFocusReason);
            verify(undo.Accessible.name.includes("둘째"));
            keyClick(Qt.Key_Space);
            finishWrites();
            compare(config.tasks.map(item=>item.id).join(","),"b,c");
            compare(tasks.undoItem.id,"a");
            findChild(tasks,"taskEntry").forceActiveFocus(Qt.TabFocusReason);
            mouseMove(root, 1, 1);
            tryVerify(() => !tasks.undoHeld);
            tasks.expireUndo();
            compare(tasks.undoStack.length,0);
            compare(config.tasks.map(item=>item.id).join(","),"b,c");
        }
        function test_task_undo_press_does_not_restore_a_new_stack_top() {
            config.applyOptions(config.normalized({animationsEnabled:false, tasksShowCompleted:true,
                tasks:[{id:"a",text:"첫째",done:false},{id:"b",text:"둘째",done:false},
                    {id:"c",text:"셋째",done:false}]}));
            root.panel = "tasks";
            tasks.changeTask("a", true);
            finishWrites();
            const undo = findChild(tasks, "taskUndo");
            verify(!!undo, "Object exists");
            tryCompare(undo, "enabled", true);
            mousePress(undo);
            tryCompare(undo, "pressed", true);
            const held = undo.heldIntent;
            verify(!!held);
            compare(held.id, "a");
            tasks.changeTask("b", true);
            finishWrites();
            tryCompare(undo, "enabled", true);
            verify(!tasks.undoIntentValid(held));
            mouseRelease(undo);
            tryCompare(undo, "pressed", false);
            tryCompare(config, "optionsSaving", false);
            compare(config.tasks.map(item => item.id).join(","), "c");
            compare(tasks.undoItem.id, "b");
            mouseClick(undo);
            finishWrites();
            tryCompare(tasks, "pendingUndo", "");
            compare(config.tasks.map(item => item.id).join(","), "b,c");
            compare(tasks.undoItem.id, "a");
        }
        function test_failed_task_undo_retains_record_and_retries() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id: "a", text: "첫째", done: false}, {id: "b", text: "둘째", done: true}]}));
            root.panel = "tasks";
            wait(20);
            tasks.changeTask("b", true);
            finishWrites();
            tryVerify(() => tasks.canUndo);
            tasks.undoRemove();
            compare(tasks.pendingUndo, "b");
            verify(!tasks.canUndo);
            compare(tasks.undoStack.length, 1);
            compare(config.tasks.length, 1);
            store.failSave();
            tryCompare(tasks, "pendingUndo", "");
            compare(config.tasks.length, 1);
            compare(tasks.undoItem.id, "b");
            verify(tasks.submissionMessage.includes("다시 시도"));
            tryVerify(() => tasks.canUndo);
            const undo = findChild(tasks, "taskUndo");
            undo.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            finishWrites();
            tryCompare(tasks, "pendingUndo", "");
            compare(config.tasks.map(item => item.id).join(","), "a,b");
            verify(config.tasks[1].done);
            compare(tasks.undoStack.length, 0);
        }
        function test_failed_task_deletion_does_not_leave_a_stale_undo() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id: "a", text: "첫째", done: false}, {id: "b", text: "둘째", done: false}]}));
            root.panel = "tasks";
            wait(20);
            tasks.changeTask("a", true);
            finishWrites();
            tryCompare(tasks, "canUndo", true);
            tasks.changeTask("b", true);
            verify(!tasks.canUndo);
            store.failSave();
            tryCompare(tasks, "canUndo", true);
            tryVerify(() => tasks.undoStack.length === 1);
            compare(tasks.undoItem.id, "a");
            compare(config.tasks.map(item => item.id).join(","), "b");
            tasks.undoRemove();
            finishWrites();
            tryCompare(tasks, "pendingUndo", "");
            compare(config.tasks.map(item => item.id).join(","), "a,b");
            compare(tasks.undoStack.length, 0);
        }
        function test_task_delete_can_be_undone_in_place_and_empty_list_is_quiet() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id: "a", text: "첫째", done: false}, {id: "b", text: "둘째", done: true}, {id: "c", text: "셋째", done: false}]}));
            root.panel = "tasks";
            wait(20);
            compare(findChild(tasks, "tasksFilter").visible, true, "the filter matters once a task is done");
            mouseClick(findChild(tasks, "taskDelete_b"));
            finishWrites();
            compare(config.tasks.map(item => item.id).join(","), "a,c");
            compare(findChild(tasks, "taskUndoRow").visible, true);
            compare(findChild(tasks, "tasksFilter").visible, false, "no completed task, no filter");
            mouseClick(findChild(tasks, "taskUndo"));
            finishWrites();
            compare(config.tasks.map(item => item.id).join(","), "a,b,c", "undo restores the same task at its place");
            compare(config.tasks[1].done, true);
            compare(findChild(tasks, "taskUndoRow").visible, false);
            config.applyOptions(config.normalized({animationsEnabled: false, tasks: []}));
            wait(20);
            compare(findChild(tasks, "tasksCount").visible, false, "an empty list shows no zero counters");
        }
        function test_task_undo_uses_surviving_neighbour_after_other_screen_edits() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id:"a",text:"첫째",done:false}, {id:"b",text:"둘째",done:true},
                    {id:"c",text:"셋째",done:false}, {id:"d",text:"넷째",done:false}]}));
            root.panel = "tasks";
            wait(20);
            tasks.changeTask("b", true);
            finishWrites();
            verify(secondScreen.remove("a"));
            finishWrites();
            compare(config.tasks.map(item => item.id).join(","), "c,d");
            tryVerify(() => tasks.canUndo);
            const undo = findChild(tasks,"taskUndo");
            undo.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            finishWrites();
            compare(config.tasks.map(item => item.id).join(","), "b,c,d");
            compare(config.tasks[0].text, "둘째");
            verify(config.tasks[0].done);
            compare(tasks.undoStack.length, 0);
        }
        function test_tasks_never_show_other_pages_messages() {
            root.panel = "tasks";
            config.applyThemeRecipe("grape-jelly");
            finishWrites();
            verify(config.settingsMessage !== "", "the theme page has its own message");
            compare(findChild(tasks, "tasksStatus").text, "", "it is not shown as a task alert");
            config.warn("설정을 저장하지 못했습니다.");
            compare(findChild(tasks, "tasksStatus").text, "");
            config.messageSticky = false;
        }
        function test_task_save_failure_is_reported_on_the_list() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasks: [{id: "a", text: "첫째", done: false}]}));
            root.panel = "tasks";
            wait(20);
            verify(firstScreen.toggle("a"));
            store.failSave();
            verify(firstScreen.message.indexOf("저장하지 못했습니다") >= 0);
            compare(secondScreen.message, "", "a list that saved nothing stays quiet");
            tryCompare(config, "savingSettings", false);
            config.messageSticky = false;
        }
        function test_several_deletions_can_all_be_undone() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id: "a", text: "첫째", done: false}, {id: "b", text: "둘째", done: false}, {id: "c", text: "셋째", done: false}]}));
            root.panel = "tasks";
            wait(20);
            mouseClick(findChild(tasks, "taskDelete_a"));
            finishWrites();
            // Wait until the surviving row has moved to its new position.
            tryVerify(() => {
                const next = findChild(tasks, "taskDelete_b");
                return next && next.mapToItem(null, 0, 0).y > 0;
            });
            mouseClick(findChild(tasks, "taskDelete_b"));
            finishWrites();
            compare(config.tasks.map(item => item.id).join(","), "c");
            mouseClick(findChild(tasks, "taskUndo"));
            finishWrites();
            compare(config.tasks.map(item => item.id).join(","), "b,c");
            verify(findChild(tasks, "taskUndoRow").visible, "the older deletion is still offered");
            mouseClick(findChild(tasks, "taskUndo"));
            finishWrites();
            compare(config.tasks.map(item => item.id).join(","), "a,b,c", "both come back in their places");
            compare(findChild(tasks, "taskUndoRow").visible, false);
        }
        function test_memo_retry_keeps_draft_until_acknowledgement() {
            root.panel = "memo";
            const note = findChild(memo, "memoText");
            const status = findChild(memo, "memoStatus");
            note.text = "보관할 메모";
            tryVerify(() => config.optionsSaving, 2000);
            store.failSave();
            tryVerify(() => memo.canRetry);
            compare(config.memo, "");
            compare(note.text, "보관할 메모");
            compare(config.memoDraft, "보관할 메모");
            const retry = findChild(memo, "memoRetrySave");
            verify(retry.visible && retry.enabled);
            verify(retry.width >= 48 && retry.height >= 48);
            retry.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(memo.retryPending);
            compare(status.text, "저장 중…");
            verify(!retry.enabled);
            verify(note.activeFocus);
            verify(!memo.retrySave(false), "a pending retry cannot submit twice");
            finishWrites();
            compare(config.memo, "보관할 메모");
            compare(note.text, config.memo);
            compare(config.memoDraft, null);
            compare(status.text, "저장됨");
            tryVerify(() => findChild(memo, "memoRetrySave") === null);
        }
        function test_memo_retry_failure_and_empty_draft() {
            root.panel = "memo";
            const note = findChild(memo, "memoText");
            note.text = "원래 메모";
            tryVerify(() => config.optionsSaving, 2000);
            finishWrites();
            note.clear();
            tryVerify(() => config.optionsSaving, 2000);
            store.failSave();
            tryVerify(() => memo.canRetry);
            compare(config.memo, "원래 메모");
            compare(config.memoDraft, "");
            compare(note.text, "");
            verify(memo.retrySave(false));
            tryVerify(() => config.pendingOptions !== null);
            store.failSave();
            tryVerify(() => memo.canRetry);
            compare(config.memoDraft, "");
            compare(config.memo, "원래 메모");
            verify(memo.retrySave(false));
            finishWrites();
            compare(config.memo, "");
            compare(config.memoDraft, null);
            compare(memo.saveFailed, false);
        }
        function test_memo_footer_shows_its_own_save_state_only() {
            root.panel = "memo";
            const note = findChild(memo, "memoText");
            const status = findChild(memo, "memoStatus");
            note.text = "";
            finishWrites();
            config.settingsMessage = "프리셋 이름을 입력해 주세요.";
            compare(status.text, "", "another page's settings message is not shown under the memo");
            note.text = "우유 사기";
            compare(status.text, "저장 중…");
            tryVerify(() => config.optionsSaving, 2000);
            finishWrites();
            compare(config.memo, "우유 사기");
            compare(status.text, "저장됨");
            compare(findChild(memo, "memoCount").visible, false, "the counter appears only near the limit");
            note.text = "가".repeat(1900);
            compare(findChild(memo, "memoCount").visible, true);
            // Leave nothing to autosave into the following tests.
            note.text = config.memo;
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
            verify(findChild(tasks, "taskEdit_second").activeFocus);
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
        function test_task_unicode_boundary_never_saves_a_damaged_draft() {
            const exact = "가".repeat(158) + "🙂";
            const id = firstScreen.add(exact);
            verify(id !== "");
            finishWrites();
            compare(config.tasks[0].text, exact);
            const invalid = "가".repeat(159) + "\uD83D";
            compare(firstScreen.add(invalid), "");
            verify(!secondScreen.rename(id, exact, invalid));
            compare(config.tasks[0].text, exact);
            compare(config.optionsSaving, false);
            const legacy = config.normalized({tasks:[
                {id:"one",text:"가".repeat(159)+"🙂",done:true},
                {id:"two",text:"가\uD83D나",done:false}
            ]}).tasks;
            compare(legacy[0].text, "가".repeat(159));
            compare(legacy[0].done, true);
            compare(legacy[1].text, "가\uFFFD나");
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
        function test_task_completion_feedback_waits_for_saved_state() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id: "a", text: "첫째", done: true}, {id: "b", text: "둘째", done: false}]}));
            root.panel = "tasks";
            wait(20);
            const bar = findChild(tasks, "tasksProgress");
            const fill = findChild(tasks, "tasksProgressFill");
            const label = findChild(tasks, "tasksCount");
            const mark = findChild(tasks, "tasksCompletionMark");
            compare(fill.displayedRatio, 0.5);
            compare(mark.visible, false);
            mouseClick(findChild(tasks, "taskToggle_b"));
            verify(config.optionsSaving);
            compare(tasks.progressPending, true);
            compare(label.text, "저장 중 · 2/2");
            compare(fill.displayedRatio, 0.5);
            compare(mark.visible, false);
            verify(bar.Accessible.name.includes("1/2 완료"));
            store.failSave();
            tryCompare(tasks, "progressPending", false);
            compare(mark.visible, false);
            compare(fill.displayedRatio, 0.5);
            verify(label.text.includes("1/2 완료"));
            mouseClick(findChild(tasks, "taskToggle_b"));
            finishWrites();
            compare(mark.visible, true);
            compare(fill.displayedRatio, 1);
            compare(label.text, "2/2 완료");
            verify(label.Accessible.name.includes("모든 할 일 완료"));
            verify(firstScreen.toggle("b"), "a change from another screen is still provisional");
            compare(tasks.progressPending, true);
            compare(mark.visible, false);
            finishWrites();
            compare(fill.displayedRatio, 0.5);
            compare(mark.visible, false);
        }
        function test_task_progress_remains_visible_while_last_delete_is_pending() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id: "a", text: "첫째", done: true}]}));
            root.panel = "tasks";
            wait(20);
            const row = findChild(tasks, "tasksProgressRow");
            const mark = findChild(tasks, "tasksCompletionMark");
            const label = findChild(tasks, "tasksCount");
            verify(mark.visible);
            verify(firstScreen.remove("a"));
            compare(row.visible, true);
            compare(mark.visible, false);
            compare(label.text, "저장 중 · 0/0");
            store.failSave();
            tryCompare(tasks, "progressPending", false);
            compare(mark.visible, true);
            verify(firstScreen.remove("a"));
            finishWrites();
            compare(row.visible, false);
            compare(mark.visible, false);
        }
        function test_task_progress_and_empty_guidance() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id: "a", text: "하나", done: true}, {id: "b", text: "둘", done: true}, {id: "c", text: "셋", done: true},
                    {id: "d", text: "넷", done: false}, {id: "e", text: "다섯", done: false}, {id: "f", text: "여섯", done: false},
                    {id: "g", text: "일곱", done: false}]}));
            root.panel = "tasks";
            wait(20);
            compare(findChild(tasks, "tasksCount").text, "3/7 완료 · 남은 4개");
            const bar = findChild(tasks, "tasksProgress");
            verify(bar.visible);
            compare(bar.Accessible.name, "할 일 진행 3/7 완료");
            compare(bar.children[0].width, bar.width * 3 / 7);
            compare(findChild(tasks, "tasksEmpty").visible, false);
            config.setOption("tasksShowCompleted", false);
            config.setOption("tasks", config.tasks.map(item => ({id: item.id, text: item.text, done: true})));
            finishWrites();
            compare(findChild(tasks, "tasksCount").text, "7/7 완료");
            const empty = findChild(tasks, "tasksEmpty");
            verify(empty.visible);
            verify(empty.text.includes("전체"), "a filtered empty list says where the tasks went");
            config.applyOptions(config.normalized({animationsEnabled: false, tasks: []}));
            wait(20);
            compare(findChild(tasks, "tasksProgressRow").visible, false);
            verify(findChild(tasks, "tasksEmpty").text.includes("추가"), "an empty list says how to start");
        }
        function test_task_rows_keyboard_move_edit_and_delete() {
            config.applyOptions(config.normalized({animationsEnabled: false, tasksShowCompleted: true,
                tasks: [{id: "a", text: "첫째", done: false}, {id: "b", text: "둘째", done: true}, {id: "c", text: "셋째", done: false}]}));
            root.panel = "tasks";
            wait(20);
            const first = findChild(tasks, "taskToggle_a");
            compare(first.Accessible.checked, false);
            compare(findChild(tasks, "taskToggle_b").Accessible.checked, true);
            first.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            verify(findChild(tasks, "taskToggle_b").activeFocus);
            verify(findChild(tasks, "taskToggle_b").visualFocus, "the focused row shows its focus ring");
            keyClick(Qt.Key_End);
            verify(findChild(tasks, "taskToggle_c").activeFocus);
            keyClick(Qt.Key_Down);
            verify(findChild(tasks, "taskToggle_c").activeFocus, "the last row stays put");
            keyClick(Qt.Key_Home);
            verify(first.activeFocus);
            keyClick(Qt.Key_Up);
            verify(first.activeFocus, "the first row stays put");
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Up);
            verify(first.activeFocus);
            compare(store.writeCount, 0, "moving never writes");
            keyClick(Qt.Key_Space);
            finishWrites();
            compare(config.tasks[0].done, true);
            tryVerify(() => findChild(tasks, "taskToggle_a").activeFocus);
            keyClick(Qt.Key_F2);
            compare(tasks.editId, "a");
            verify(entry.activeFocus);
            compare(entry.text, "첫째");
            tasks.finishEdit(true, "");
            tryVerify(() => findChild(tasks, "taskEdit_a").activeFocus);
            findChild(tasks, "taskToggle_c").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(tasks.editId, "c", "Enter edits instead of toggling");
            compare(config.tasks[2].done, false);
            tasks.finishEdit(false, "");
            findChild(tasks, "taskToggle_b").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Delete);
            finishWrites();
            compare(config.tasks.map(item => item.id).join(","), "a,c");
            tryVerify(() => findChild(tasks, "taskToggle_c") && findChild(tasks, "taskToggle_c").activeFocus);
            compare(tasks.undoItem.id, "b", "a keyboard delete can be undone like a tap");
            keyClick(Qt.Key_Delete, Qt.ControlModifier);
            compare(config.tasks.length, 2, "a modified Delete is not a delete");
        }
        function test_long_task_wraps_to_two_lines_and_keeps_full_name() {
            const long = "주간 회의 자료를 정리하고 지난 분기 매출 보고서의 오류를 확인한 뒤 팀원에게 공유하고 다음 주 일정까지 미리 맞춰 두기";
            config.applyOptions(config.normalized({animationsEnabled: false, tasks: [{id: "long", text: long, done: false}]}));
            root.panel = "tasks";
            wait(20);
            const toggle = findChild(tasks, "taskToggle_long");
            compare(toggle.Accessible.name, long);
            let label = null;
            const queue = [toggle.contentItem];
            while (queue.length && !label) {
                const item = queue.shift();
                if (item.text === long) label = item;
                else for (const child of item.children) queue.push(child);
            }
            verify(label);
            compare(label.maximumLineCount, 2);
            verify(label.truncated, "a long task is cut after two lines");
            compare(label.lineCount, 2);
            verify(toggle.height >= 48);
            verify(findChild(tasks, "taskEdit_long").width >= 48 && findChild(tasks, "taskEdit_long").height >= 48);
        }
    }
}
