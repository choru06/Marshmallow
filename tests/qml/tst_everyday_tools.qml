// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell

Item {
    id: root
    width: 900
    height: 900
    EverydayTheme { id: sampleTheme }
    EverydayState { id: sampleState; theme: sampleTheme }
    Component { id: toolsComponent; Shell.ToolsPanel { stateModel: sampleState; width: 400; height: 620 } }
    Component { id: surfaceComponent; Shell.Surface { stateModel: sampleState; width: 800; height: 800 } }
    TestCase {
        id: suite
        name: "EverydayTools"
        when: windowShown
        property var widget: null
        function init() {
            sampleState.page = "tools";
            sampleState.toolTab = "units";
            sampleTheme.isDark = false;
            Quickshell.clipboardText = "";
        }
        function create(component, options) {
            widget = createTemporaryObject(component, root, options || {});
            verify(widget !== null);
            waitForRendering(widget);
        }
        function child(name) {
            const item = findChild(widget, name);
            verify(item !== null, "Missing " + name);
            return item;
        }
        function typeInto(name, text) {
            const item = child(name);
            item.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_A, Qt.ControlModifier);
            for (let i = 0; i < text.length; i++) keyClick(text[i].toUpperCase().charCodeAt(0));
        }
        function click(item) {
            item.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            mouseClick(item, item.width / 2, item.height / 2);
        }
        function test_unit_input_swap_invalid_and_copy() {
            create(toolsComponent);
            typeInto("unitAmount", "25.4");
            const result = child("unitResult");
            compare(result.value, "2.54 cm");
            click(findChild(result, "copyResult"));
            compare(Quickshell.clipboardText, "2.54");
            click(child("swapUnits"));
            compare(child("unitAmount").text, "25.4");
            compare(result.value, "254 mm");
            typeInto("unitAmount", "oops");
            compare(result.valid, false);
            compare(findChild(result, "copyResult").visible, false);
            compare(Quickshell.clipboardText, "2.54");
        }
        function test_choices_work_with_real_keyboard() {
            create(toolsComponent);
            const category = child("unitCategory");
            const previousFrom = child("unitFrom");
            previousFrom.forceActiveFocus(Qt.TabFocusReason);
            for (let i = 0; i < 5; i++) keyClick(Qt.Key_Down);
            compare(previousFrom.currentValue, "ft");
            category.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(category, "currentIndex", 1);
            const from = child("unitFrom"), to = child("unitTo");
            compare(from.currentValue, "deg");
            tryCompare(to, "currentValue", "rad");
            typeInto("unitAmount", "180");
            verify(child("unitResult").value.startsWith("3.14159265359"));
        }
        function test_ratio_axis_rounding_and_percent_validation() {
            create(toolsComponent);
            click(child("toolTab_ratio"));
            compare(child("ratioResult").value, "1280 × 720 px");
            typeInto("ratioWidth", "3"); typeInto("ratioHeight", "2"); typeInto("ratioTarget", "1000");
            compare(child("ratioResult").value, "1000 × 667 px");
            verify(child("ratioResult").detail.includes("반올림"));
            typeInto("ratioWidth", "0");
            compare(child("ratioResult").valid, false);
            const mode = child("percentMode");
            mode.forceActiveFocus(Qt.TabFocusReason); keyClick(Qt.Key_Down);
            typeInto("percentBase", "0");
            compare(child("percentResult").valid, false);
            typeInto("percentBase", "100"); typeInto("percentAmount", "150");
            compare(child("percentResult").value, "50%");
            click(findChild(child("percentResult"), "copyResult"));
            compare(Quickshell.clipboardText, "50");
        }
        function test_color_modes_preserve_values_and_reject_invalid_rgb() {
            create(toolsComponent);
            click(child("toolTab_color"));
            typeInto("colorForeground", "#ff0000");
            const mode = child("colorMode");
            mode.forceActiveFocus(Qt.TabFocusReason); keyClick(Qt.Key_Down);
            compare(child("colorRed").text, "255");
            compare(child("colorGreen").text, "0");
            typeInto("colorRed", "256");
            compare(child("colorPreview").visible, false);
            typeInto("colorRed", "128");
            mode.forceActiveFocus(Qt.TabFocusReason); keyClick(Qt.Key_Up);
            compare(child("colorForeground").text, "#800000");
        }
        function test_tabs_roving_keys_and_inputs_survive_switches() {
            create(toolsComponent);
            typeInto("unitAmount", "123");
            const tab = child("toolTab_units");
            tab.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(widget.currentTool, "ratio");
            keyClick(Qt.Key_End);
            compare(widget.currentTool, "date");
            keyClick(Qt.Key_Home);
            compare(widget.currentTool, "units");
            compare(child("unitAmount").text, "123");
            compare(child("toolTab_ratio").activeFocusOnTab, false);
        }
        function test_narrow_short_form_scrolls_to_real_focus() {
            create(toolsComponent, {width: 300, height: 140});
            click(child("toolTab_ratio"));
            const field = child("ratioWidth");
            field.forceActiveFocus(Qt.TabFocusReason);
            const last = findChild(child("percentResult"), "copyResult");
            let reached = false;
            for (let i = 0; i < 30; i++) {
                if (last.activeFocus) { reached = true; break; }
                keyClick(Qt.Key_Tab); wait(5);
            }
            verify(reached, "Last result is reachable with Tab");
            const mapped = last.mapToItem(widget, 0, 0);
            verify(mapped.y >= 0 && mapped.y + last.height <= widget.height + 1, "Focused control stays visible");
            verify(last.width >= 48 && last.height >= 48);
            keyClick(Qt.Key_Space);
            compare(Quickshell.clipboardText, "50");
        }
        function test_controls_route_to_tools_and_capture() {
            sampleState.page = "controls";
            create(surfaceComponent);
            const entry = child("openTools");
            click(entry);
            tryCompare(sampleState, "page", "tools");
            tryVerify(() => findChild(widget, "unitAmount") !== null);
            sampleState.page = "controls";
            tryVerify(() => findChild(widget, "captureScreen") !== null);
            click(child("captureScreen"));
            tryCompare(sampleState, "page", "capture");
            tryVerify(() => findChild(widget, "captureStart") !== null);
            verify(child("captureStart").enabled);
        }
        function test_surface_small_tools_all_tabs_and_escape() {
            create(surfaceComponent, {width: 300, height: 240});
            for (const tab of ["units", "ratio", "color", "date"]) {
                click(child("toolTab_" + tab));
                compare(sampleState.toolTab, tab);
            }
            keyClick(Qt.Key_Escape);
            compare(sampleState.page, "");
        }
        function test_night_and_reduced_motion_all_tools() {
            sampleTheme.isDark = true;
            create(toolsComponent, {width: 300, height: 500});
            for (const tab of ["units", "ratio", "color", "date"]) {
                click(child("toolTab_" + tab));
                waitForRendering(widget);
                verify(child("toolTab_" + tab).width >= 48);
            }
        }
    }
}
