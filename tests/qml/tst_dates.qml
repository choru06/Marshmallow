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
            wait(20);
            mouseClick(item, item.width / 2, item.height / 2);
        }
        function cleanup() { widget = null; }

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
    }
}
