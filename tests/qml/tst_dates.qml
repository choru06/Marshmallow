// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell
import "shell/CivilDate.js" as CivilDate

Item {
    id: root
    width: 800
    height: 900
    QtObject {
        id: dateTestTheme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color stroke: "#d9b4c0"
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
    Component {
        id: dateComponent
        Shell.DateCalculator {
            theme: dateTestTheme
            today: new Date(2026, 11, 2)
            width: 400
            height: 600
        }
    }
    SignalSpy { id: copied; target: suite.widget; signalName: "copyRequested" }
    TestCase {
        id: suite
        name: "DateTools"
        when: windowShown
        property var widget: null
        function create(component, options) {
            widget = createTemporaryObject(component, root, options || {});
            verify(widget !== null);
            waitForRendering(widget);
            copied.clear();
            return widget;
        }
        function child(name) {
            const item = findChild(widget, name);
            verify(item !== null, name);
            return item;
        }
        function replaceText(field, value) {
            field.forceActiveFocus(Qt.OtherFocusReason);
            keyClick(Qt.Key_A, Qt.ControlModifier);
            for (let i = 0; i < value.length; i++) keyClick(value.charCodeAt(i));
        }
        function clickVisible(item) {
            item.forceActiveFocus(Qt.TabFocusReason);
            verify(waitForPolish(item.Window.window));
            tryVerify(() => isVisibleInScroll(item), 1000, item.objectName + " is inside the viewport");
            mouseClick(item, item.width / 2, item.height / 2);
        }
        function isVisibleInScroll(item) {
            const scroller = child("dateCalculatorScroll");
            const position = item.mapToItem(scroller, 0, 0);
            return item.visible && item.width > 0 && item.height > 0
                && position.y >= -1 && position.y + item.height <= scroller.height + 1
                && position.x >= -1 && position.x + item.width <= scroller.width + 1;
        }
        function test_typed_dates_survive_the_minute_clock() {
            create(dateComponent);
            compare(child("dateStart").text, "2026-12-02");
            compare(child("dateEnd").text, "2026-12-09");
            replaceText(child("dateStart"), "2027-05-01");
            replaceText(child("dateEnd"), "2027-0");
            // The shell's minute clock ticks, then the date changes at midnight.
            widget.today = new Date(2026, 11, 2, 0, 1);
            widget.today = new Date(2026, 11, 3);
            compare(child("dateStart").text, "2027-05-01", "a typed date is never reset by the clock");
            compare(child("dateEnd").text, "2027-0", "a half-typed date is not wiped");
            clickVisible(child("dateUseToday"));
            compare(child("dateStart").text, "2026-12-03", "오늘 follows the clock on request");
        }
        function useWeekdays() {
            const mode = child("dateCountingMode");
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            compare(widget.weekdaysOnly, true);
        }
        function cleanup() { widget = null; }

        function test_touch_keyboard_date_forms_are_accepted_and_normalized() {
            create(dateComponent);
            replaceText(child("dateStart"), "2024. 2. 28.");
            replaceText(child("dateEnd"), "20240301");
            compare(widget.difference, 2);
            compare(child("dateStartError").visible, false);
            child("dateEnd").forceActiveFocus(Qt.OtherFocusReason);
            compare(child("dateStart").text, "2024-02-28", "finishing an edit shows the canonical date");
            replaceText(child("dateStart"), "02/28/2024");
            compare(widget.startDate, null);
            compare(child("dateStartError").visible, true);
        }
        function test_date_fields_real_input_and_swap() {
            create(dateComponent);
            replaceText(child("dateStart"), "2024-02-28");
            replaceText(child("dateEnd"), "2024-03-01");
            compare(widget.difference, 2);
            verify(child("dateDifferenceResult").text.includes("2일 뒤"));
            clickVisible(child("dateSwap"));
            compare(widget.difference, -2);
            verify(child("dateDifferenceResult").text.includes("2일 전"));
            clickVisible(child("dateCopyDifference"));
            compare(copied.count, 1);
            compare(copied.signalArguments[0][0], "-2");
            clickVisible(child("dateUseToday"));
            compare(child("dateStart").text, "2026-12-02");
        }
        function test_date_invalid_values_disable_results() {
            create(dateComponent);
            replaceText(child("dateStart"), "2025-02-29");
            compare(widget.difference, null);
            verify(child("dateStartError").visible);
            verify(!child("dateCopyDifference").enabled);
            verify(!child("dateCopyResult").enabled);
            replaceText(child("dateStart"), "2024-02-29");
            verify(!child("dateStartError").visible);
            replaceText(child("dateEnd"), "0000-01-01");
            verify(child("dateEndError").visible);
            verify(!child("dateCopyDifference").enabled);
            replaceText(child("dateEnd"), "2024-02-29");
            compare(widget.difference, 0);
            verify(child("dateCopyDifference").enabled);
        }
        function test_date_invalid_fields_are_marked_and_announced() {
            create(dateComponent);
            replaceText(child("dateStart"), "2025-02-29");
            verify(child("dateStart").invalid, "an impossible date marks its own field");
            compare(child("dateStart").background.border.width, 2);
            compare(child("dateStart").background.border.color, widget.theme.berry);
            compare(child("dateStartError").Accessible.role, Accessible.AlertMessage);
            verify(!child("dateEnd").invalid);
            replaceText(child("dateStart"), "2024-02-29");
            verify(!child("dateStart").invalid);
            replaceText(child("dateOffset"), "1.5");
            verify(child("dateOffset").invalid);
            compare(child("dateOffsetError").Accessible.role, Accessible.AlertMessage);
            compare(child("dateEndError").Accessible.role, Accessible.AlertMessage);
        }
        function test_date_add_subtract_and_range_error() {
            create(dateComponent);
            replaceText(child("dateStart"), "2024-02-28");
            replaceText(child("dateOffset"), "1");
            compare(CivilDate.formatIso(widget.shiftedDate), "2024-02-29");
            clickVisible(child("dateCopyResult"));
            compare(copied.signalArguments[0][0], "2024-02-29");
            clickVisible(child("dateReverseOffset"));
            compare(CivilDate.formatIso(widget.shiftedDate), "2024-02-27");
            replaceText(child("dateStart"), "0001-01-01");
            compare(widget.shiftedDate, null);
            verify(child("dateOffsetError").text.includes("범위"));
            replaceText(child("dateOffset"), "1.5");
            verify(child("dateOffsetError").text.includes("정수"));
            verify(!child("dateReverseOffset").enabled);
            verify(!child("dateCopyResult").enabled);
        }
        function test_calendar_month_year_week_offsets_and_mode_roundtrip() {
            create(dateComponent);
            replaceText(child("dateStart"), "2024-01-31");
            replaceText(child("dateOffset"), "1");
            const unit = child("dateOffsetUnit");
            unit.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            compare(unit.currentValue, "week");
            compare(CivilDate.formatIso(widget.shiftedDate), "2024-02-07");
            keyClick(Qt.Key_Down);
            compare(unit.currentValue, "month");
            compare(CivilDate.formatIso(widget.shiftedDate), "2024-02-29");
            verify(child("dateClampNotice").visible);
            clickVisible(child("dateCopyResult"));
            compare(copied.signalArguments[0][0], "2024-02-29");
            replaceText(child("dateOffset"), "2");
            compare(CivilDate.formatIso(widget.shiftedDate), "2024-03-31");
            verify(!child("dateClampNotice").visible);
            replaceText(child("dateStart"), "2024-02-29");
            replaceText(child("dateOffset"), "1");
            unit.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            compare(unit.currentValue, "year");
            compare(CivilDate.formatIso(widget.shiftedDate), "2025-02-28");
            verify(child("dateClampNotice").visible);
            compare(widget.periodCount, CivilDate.difference(widget.startDate, widget.endDate));
            useWeekdays();
            verify(!unit.visible);
            compare(CivilDate.formatIso(widget.shiftedDate), "2024-03-01");
            verify(!child("dateClampNotice").visible);
            child("dateCountingMode").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Up);
            compare(unit.currentValue, "year");
            compare(child("dateOffset").text, "1");
            compare(CivilDate.formatIso(widget.shiftedDate), "2025-02-28");
            replaceText(child("dateStart"), "9999-12-31");
            compare(widget.shiftedDate, null);
            verify(!child("dateCopyResult").enabled);
            clickVisible(child("dateReverseOffset"));
            compare(CivilDate.formatIso(widget.shiftedDate), "9998-12-31");
            widget.width = 240; widget.height = 140;
            const copy = child("dateCopyResult");
            copy.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => isVisibleInScroll(copy));
            keyClick(Qt.Key_Space);
            compare(copied.signalArguments[1][0], "9998-12-31");
        }
        function test_shifted_date_becomes_comparison_without_changing_origin() {
            create(dateComponent, {width: 300, height: 240});
            replaceText(child("dateStart"), "2024-01-31");
            replaceText(child("dateOffset"), "1");
            const unit = child("dateOffsetUnit");
            unit.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Down);
            compare(unit.currentValue, "month");
            const apply = child("dateUseShifted");
            verify(apply.enabled);
            verify(apply.Accessible.name.includes("2024-02-29"));
            clickVisible(apply);
            compare(child("dateEnd").text, "2024-02-29");
            compare(child("dateStart").text, "2024-01-31");
            compare(child("dateOffset").text, "1");
            compare(unit.currentValue, "month");
            compare(widget.difference, 29);
            compare(copied.count, 0, "applying does not touch the clipboard");
            const differenceCopy = child("dateCopyDifference");
            tryVerify(() => differenceCopy.activeFocus && isVisibleInScroll(differenceCopy));
            keyClick(Qt.Key_Space);
            compare(copied.signalArguments[0][0], "29");
            replaceText(child("dateOffset"), "-1");
            apply.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(child("dateEnd").text, "2023-12-31");
            compare(widget.difference, -31);
            useWeekdays();
            replaceText(child("dateStart"), "2026-12-04");
            replaceText(child("dateOffset"), "1");
            clickVisible(apply);
            compare(child("dateEnd").text, "2026-12-07");
            compare(widget.periodCount, 2, "period includes both weekdays");
            replaceText(child("dateOffset"), "1.5");
            verify(!apply.enabled);
            verify(!widget.useShiftedAsComparison());
            compare(child("dateEnd").text, "2026-12-07");
            verify(apply.width >= 48 && apply.height >= 48);
        }
        function test_date_keyboard_swap_and_sign_flip() {
            create(dateComponent, {width: 300, height: 240});
            const swap = child("dateSwap");
            swap.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(child("dateStart").text, "2026-12-09");
            compare(child("dateEnd").text, "2026-12-02");
            compare(widget.difference, -7);
            const reverse = child("dateReverseOffset");
            reverse.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(child("dateOffset").text, "-7");
            compare(CivilDate.formatIso(widget.shiftedDate), "2026-12-02");
            keyClick(Qt.Key_Space);
            compare(child("dateOffset").text, "7");
            compare(CivilDate.formatIso(widget.shiftedDate), "2026-12-16");
            const copy = child("dateCopyResult");
            copy.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(copied.count, 1);
            compare(copied.signalArguments[0][0], "2026-12-16");
        }
        function test_date_dst_boundaries_and_upper_limit() {
            create(dateComponent);
            replaceText(child("dateStart"), "2026-03-07");
            replaceText(child("dateEnd"), "2026-03-09");
            compare(widget.difference, 2);
            replaceText(child("dateStart"), "2026-10-31");
            replaceText(child("dateEnd"), "2026-11-02");
            compare(widget.difference, 2);
            replaceText(child("dateStart"), "9999-12-31");
            replaceText(child("dateOffset"), "1");
            compare(widget.shiftedDate, null);
            verify(child("dateOffsetError").text.includes("범위"));
            verify(!child("dateCopyResult").enabled);
            replaceText(child("dateOffset"), "0");
            compare(CivilDate.formatIso(widget.shiftedDate), "9999-12-31");
            verify(child("dateCopyResult").enabled);
            verify(!child("dateReverseOffset").enabled);
        }
        function test_date_narrow_keyboard_reaches_bottom_and_copy() {
            create(dateComponent, {width: 300, height: 240});
            const scroller = child("dateCalculatorScroll");
            const first = child("dateStart");
            const last = child("dateCopyResult");
            first.forceActiveFocus(Qt.TabFocusReason);
            for (let i = 0; i < 20 && !last.activeFocus; i++) keyClick(Qt.Key_Tab);
            verify(last.activeFocus, "bottom copy reachable by Tab");
            verify(scroller.contentY > 0);
            const position = last.mapToItem(scroller, 0, 0);
            verify(position.y >= -1 && position.y + last.height <= scroller.height + 1, "focused bottom button stays visible");
            verify(last.width >= 48 && last.height >= 48);
            keyClick(Qt.Key_Space);
            compare(copied.count, 1);
            compare(copied.signalArguments[0][0], "2026-12-09");
            verify(first.width >= 48 && first.height >= 48);
        }
        function test_inclusive_calendar_period_copy_and_mode_roundtrip() {
            create(dateComponent, {width: 300, height: 240});
            replaceText(child("dateStart"), "2024-02-28");
            replaceText(child("dateEnd"), "2024-03-01");
            replaceText(child("dateOffset"), "1");
            const unit = child("dateOffsetUnit");
            unit.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            compare(unit.currentValue, "week");
            compare(widget.periodCount, 2);
            const mode = child("dateCountingMode");
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            compare(widget.weekdaysOnly, true);
            keyClick(Qt.Key_Down);
            compare(mode.currentValue, "inclusive");
            verify(widget.inclusivePeriod && !widget.weekdaysOnly);
            compare(widget.periodCount, 3);
            compare(child("dateDifferenceResult").text, "기간 3일");
            verify(child("dateInclusiveNotice").visible);
            verify(!child("dateWeekdayNotice").visible);
            verify(unit.visible);
            compare(unit.currentValue, "week");
            compare(CivilDate.formatIso(widget.shiftedDate), "2024-03-06");
            const copy = child("dateCopyDifference");
            clickVisible(copy);
            compare(copied.signalArguments[0][0], "3");
            clickVisible(child("dateSwap"));
            compare(widget.periodCount, -3);
            compare(child("dateDifferenceResult").text, "기간 3일 · 역순");
            clickVisible(copy);
            compare(copied.signalArguments[1][0], "-3");
            replaceText(child("dateEnd"), "2024-03-01");
            compare(widget.periodCount, 1);
            compare(child("dateDifferenceResult").text, "기간 1일");
            replaceText(child("dateEnd"), "2025-02-29");
            compare(widget.periodCount, null);
            verify(!copy.enabled);
            replaceText(child("dateEnd"), "2024-02-28");
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Up);
            keyClick(Qt.Key_Up);
            compare(mode.currentValue, "calendar");
            compare(widget.periodCount, -2);
            verify(!child("dateInclusiveNotice").visible);
            compare(child("dateStart").text, "2024-03-01");
            compare(child("dateOffset").text, "1");
            compare(unit.currentValue, "week");
        }
        function test_weekday_period_includes_endpoints_and_mode_preserves_inputs() {
            create(dateComponent);
            replaceText(child("dateStart"), "2026-12-04");
            replaceText(child("dateEnd"), "2026-12-07");
            replaceText(child("dateOffset"), "1");
            compare(widget.periodCount, 3);
            useWeekdays();
            compare(widget.periodCount, 2);
            verify(child("dateWeekdayNotice").text.includes("공휴일은 포함"));
            verify(child("dateWeekdayNotice").text.includes("양 끝 날짜"));
            clickVisible(child("dateCopyDifference"));
            compare(copied.signalArguments[0][0], "2");
            clickVisible(child("dateSwap"));
            compare(widget.periodCount, -2);
            verify(child("dateDifferenceResult").text.includes("역순"));
            clickVisible(child("dateCopyDifference"));
            compare(copied.signalArguments[1][0], "-2");
            const mode = child("dateCountingMode");
            mode.forceActiveFocus(Qt.TabFocusReason); keyClick(Qt.Key_Up);
            compare(widget.weekdaysOnly, false);
            compare(widget.periodCount, -3);
            compare(child("dateStart").text, "2026-12-07");
            compare(child("dateEnd").text, "2026-12-04");
            compare(child("dateOffset").text, "1");
        }
        function test_weekday_offsets_skip_weekends_keep_zero_and_validate_range() {
            create(dateComponent);
            useWeekdays();
            replaceText(child("dateStart"), "2026-12-05");
            replaceText(child("dateOffset"), "1");
            compare(CivilDate.formatIso(widget.shiftedDate), "2026-12-07");
            clickVisible(child("dateCopyResult"));
            compare(copied.signalArguments[0][0], "2026-12-07");
            clickVisible(child("dateReverseOffset"));
            compare(CivilDate.formatIso(widget.shiftedDate), "2026-12-04");
            replaceText(child("dateOffset"), "0");
            compare(CivilDate.formatIso(widget.shiftedDate), "2026-12-05");
            replaceText(child("dateStart"), "9999-12-31");
            replaceText(child("dateOffset"), "1");
            compare(widget.shiftedDate, null);
            verify(!child("dateCopyResult").enabled);
            replaceText(child("dateOffset"), "-1");
            compare(CivilDate.formatIso(widget.shiftedDate), "9999-12-30");
            replaceText(child("dateOffset"), "1.5");
            verify(!child("dateCopyResult").enabled);
        }
        function test_weekday_same_dates_and_holidays_have_explicit_semantics() {
            create(dateComponent);
            useWeekdays();
            for (const pair of [["2026-12-04", 1], ["2026-12-05", 0], ["2026-12-06", 0], ["2026-12-25", 1]]) {
                replaceText(child("dateStart"), pair[0]); replaceText(child("dateEnd"), pair[0]);
                compare(widget.periodCount, pair[1]);
                compare(child("dateDifferenceResult").text, "평일 " + pair[1] + "일");
            }
            replaceText(child("dateEnd"), "2026-02-30");
            compare(widget.periodCount, null);
            verify(!child("dateCopyDifference").enabled);
        }
        function test_weekday_narrow_focus_survives_result_and_viewport_changes() {
            create(dateComponent, {width: 300, height: 240});
            useWeekdays();
            replaceText(child("dateStart"), "2026-12-05");
            replaceText(child("dateOffset"), "1");
            const last = child("dateCopyResult");
            child("dateStart").forceActiveFocus(Qt.TabFocusReason);
            for (let i = 0; i < 20 && !last.activeFocus; i++) keyClick(Qt.Key_Tab);
            verify(last.activeFocus);
            tryVerify(() => isVisibleInScroll(last));
            widget.height = 140;
            widget.width = 240;
            tryVerify(() => isVisibleInScroll(last));
            child("dateStart").text = "invalid";
            verify(!last.enabled);
            child("dateStart").text = "2026-12-05";
            last.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => isVisibleInScroll(last));
            verify(last.width >= 48 && last.height >= 48);
            keyClick(Qt.Key_Space);
            compare(copied.signalArguments[0][0], "2026-12-07");
        }
    }
}
