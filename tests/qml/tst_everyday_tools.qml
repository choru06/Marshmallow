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
    Component { id: zonesComponent; Shell.SnapZoneEditor { theme: sampleTheme; width: 400; height: 620; ready: true } }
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
            sampleTheme.motionEnabled = false;
            sampleTheme.reducedMotion = true;
            sampleTheme.fades = false;
            sampleTheme.travel = 0;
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
            verify(waitForPolish(item.Window.window));
            tryVerify(() => item.enabled && fullyVisible(item), 1000,
                item.objectName + " is enabled and inside its clipping viewport before clicking");
            mouseClick(item, item.width / 2, item.height / 2);
        }
        function fullyVisible(item) {
            if (!item.visible || item.width <= 0 || item.height <= 0) return false;
            const position = item.mapToItem(widget, 0, 0);
            if (position.x < -1 || position.y < -1 || position.x + item.width > widget.width + 1
                    || position.y + item.height > widget.height + 1) return false;
            let ancestor = item.parent;
            while (ancestor) {
                if (ancestor.clip) {
                    const p = item.mapToItem(ancestor, 0, 0);
                    if (p.x < -1 || p.y < -1 || p.x + item.width > ancestor.width + 1
                            || p.y + item.height > ancestor.height + 1) return false;
                }
                ancestor = ancestor.parent;
            }
            return true;
        }
        function toolPage(item) {
            while (item && item.scroller === undefined) item = item.parent;
            verify(item !== null, "Control belongs to a scrollable tool page");
            return item;
        }
        function settleLayout() {
            verify(waitForPolish(widget.Window.window));
            // Request a frame explicitly so queued focus/layout callbacks have
            // completed before asserting that a manual scroll did not move.
            widget.Window.window.update();
            verify(waitForRendering(widget));
        }
        function selectColorMode(index) {
            const mode = child("colorMode");
            mode.forceActiveFocus(Qt.TabFocusReason);
            for (let i = 0; i < 3 && mode.currentIndex !== index; i++)
                keyClick(mode.currentIndex < index ? Qt.Key_Down : Qt.Key_Up);
            compare(mode.currentIndex, index);
        }
        function test_snap_zone_preset_replaces_draft_not_active_revision() {
            create(zonesComponent);
            widget.slots=["creative","development","everyday"].map(id=>({id:id,revision:"missing",count:0}));
            widget.revision="active-revision";
            widget.savedRows="[]";
            widget.usePreset();
            compare(widget.rows.length,3);
            compare(widget.rows[0].bounds[2],7000);
            compare(widget.revision,"active-revision");
            compare(widget.savedRows,"[]");
            verify(widget.dirty);
            widget.profileSlot=1;
            widget.usePreset();
            compare(widget.rows[0].name,"editor");
            compare(widget.rows[0].bounds[2],6000);
            widget.profileSlot=2;
            widget.usePreset();
            compare(widget.rows.length,2);
        }
        function test_snap_zone_editor_preview_and_numeric_edit() {
            create(zonesComponent);
            click(child("zoneAdd"));
            compare(widget.rows.length,1);
            compare(widget.rows[0].name,"zone1");
            verify(widget.dirty);
            child("zoneName").text="main";
            child("zoneCoordinate2").text="70.25";
            click(child("zoneApply"));
            compare(widget.rows[0].name,"main");
            compare(widget.rows[0].bounds[2],7025);
            child("zoneCoordinate2").text="0";
            verify(!widget.applyFields());
            compare(widget.rows[0].bounds[2],7025);
            widget.beginDraw();
            verify(!widget.drawing);
            compare(widget.selected,0);
            child("zoneCoordinate2").text="72.5";
            widget.beginDraw();
            verify(widget.drawing);
            compare(widget.rows[0].bounds[2],7250);
            widget.addBounds([7250,0,10000,10000]);
            compare(widget.rows.length,2);
            compare(widget.rows[1].bounds[0],7250);
            widget.select(0);
            compare(child("zoneCoordinate2").text,"72.5");
        }
        function test_shared_tool_geometry_tracks_theme_radius_and_touch_minimum() {
            create(toolsComponent);
            const field = child("unitAmount");
            const choice = child("unitFrom");
            const result = child("unitResult");
            const oldRadius = sampleTheme.radius;
            sampleTheme.radius = 0;
            compare(field.background.radius, 0);
            compare(choice.background.radius, 0);
            compare(result.radius, 0);
            sampleTheme.radius = 48;
            tryVerify(() => field.background.radius > 0 && choice.background.radius > 0 && result.radius > 0);
            verify(field.background.radius <= field.height / 2);
            verify(choice.background.radius <= choice.height / 2);
            verify(field.height >= 48 && choice.height >= 48);
            sampleTheme.radius = oldRadius;
        }
        function test_transfer_planning_uses_live_inputs_and_explicit_copy() {
            create(toolsComponent,{width:300,height:500});
            click(child("transferPlanningToggle"));
            const size=child("transferSize");
            const speed=child("transferSpeed");
            const efficiency=child("transferEfficiency");
            const result=child("transferResult");
            size.text="1";
            speed.text="100";
            efficiency.text="100";
            tryVerify(()=>result.valid);
            compare(result.value,"1분 20초");
            click(findChild(result,"copyResult"));
            compare(Quickshell.clipboardText,"80");
            speed.text="0";
            verify(!result.valid);
            efficiency.text="80";
            speed.text="100";
            compare(result.value,"1분 40초");
            const mode=child("transferMode");
            mode.currentIndex=1;
            child("transferDuration").text="2";
            tryVerify(()=>result.valid && result.value.includes("Mbps"));
            verify(!speed.visible);
            click(child("transferPlanningToggle"));
            verify(!result.visible);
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
        function test_reverse_conversion_reuses_result_and_keeps_plain_swap() {
            create(toolsComponent);
            const reverse = child("unitReverseResult");
            const result = child("unitResult");
            typeInto("unitAmount", "25.4");
            compare(result.value,"2.54 cm");
            verify(reverse.enabled);
            verify(reverse.height >= 48);
            click(reverse);
            compare(child("unitAmount").text,"2.54");
            compare(child("unitFrom").currentValue,"cm");
            compare(child("unitTo").currentValue,"mm");
            compare(result.value,"25.4 mm");
            reverse.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(child("unitAmount").text,"25.4");
            compare(result.value,"2.54 cm");
            click(child("swapUnits"));
            compare(child("unitAmount").text,"25.4");
            compare(result.value,"254 mm");
            typeInto("unitAmount","oops");
            verify(!reverse.enabled);
            compare(child("unitAmount").text,"oops");
            compare(Quickshell.clipboardText,"");
            // A valid output can exceed the accepted input range.
            child("unitAmount").text = "1e12";
            verify(result.valid);
            verify(!reverse.enabled);
            verify(reverse.disabledReason.length > 0);
        }

        function test_unit_comparison_live_values_and_copy() {
            create(toolsComponent, {width: 300, height: 240});
            typeInto("unitAmount", "25.4");
            const toggle = child("unitComparisonToggle");
            compare(findChild(widget, "unitComparison_mm"), null);
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            const hasExpandedState = typeof toggle.Accessible.expanded === "boolean";
            verify(hasExpandedState ? toggle.Accessible.expandable : toggle.Accessible.checkable);
            verify(hasExpandedState ? toggle.Accessible.expanded : toggle.Accessible.checked);
            compare(child("unitComparisonValue_in").text, "1 in");
            compare(child("unitComparisonValue_cm").text, "2.54 cm");
            compare(child("unitResult").value, "2.54 cm");
            const copy = child("unitComparisonCopy_in");
            copy.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(copy));
            verify(copy.width >= 48 && copy.height >= 48);
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText, "1");
            compare(child("unitAmount").text, "25.4");
            compare(child("unitTo").currentValue, "cm");
            typeInto("unitAmount", "50.8");
            compare(child("unitComparisonCopy_in"), copy, "value edits keep delegates");
            compare(child("unitComparisonValue_in").text, "2 in");
            typeInto("unitAmount", "oops");
            verify(child("unitComparisonNotice").visible);
            tryVerify(() => findChild(widget, "unitComparisonCopy_in") === null);
            compare(Quickshell.clipboardText, "1");
            typeInto("unitAmount", "25.4");
            verify(!child("unitComparisonNotice").visible);
            click(child("swapUnits"));
            compare(child("unitComparisonValue_mm").text, "254 mm");
            const category = child("unitCategory");
            category.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(category, "currentValue", "angle");
            tryVerify(() => findChild(widget, "unitComparisonCopy_in") === null);
            typeInto("unitAmount", "180");
            compare(child("unitComparisonValue_turn").text, "0.5 회전");
            const turn = child("unitComparisonCopy_turn");
            turn.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(turn));
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText, "0.5");
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(!(hasExpandedState ? toggle.Accessible.expanded : toggle.Accessible.checked));
            tryVerify(() => findChild(widget, "unitComparisonCopy_turn") === null);
            verify(toggle.activeFocus);
        }
        function test_unit_comparison_can_copy_valid_targets_when_one_underflows() {
            create(toolsComponent);
            const to = child("unitTo");
            to.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Down);
            compare(to.currentValue, "km");
            child("unitAmount").text = "5e-324";
            verify(!child("unitResult").valid);
            click(child("unitComparisonToggle"));
            verify(!child("unitComparisonCopy_km").enabled);
            verify(child("unitComparisonCopy_mm").enabled);
            click(child("unitComparisonCopy_mm"));
            compare(Quickshell.clipboardText, "5e-324");
        }
        function test_new_unit_categories_are_keyboard_accessible_and_copyable() {
            create(toolsComponent);
            const category = child("unitCategory");
            category.forceActiveFocus(Qt.TabFocusReason);
            for (let i = 0; i < 5; ++i) keyClick(Qt.Key_Down);
            tryCompare(category, "currentValue", "area");
            tryCompare(child("unitFrom"), "currentValue", "m2");
            tryCompare(child("unitTo"), "currentValue", "cm2");
            typeInto("unitAmount", "1");
            const result = child("unitResult");
            compare(result.value, "10000 cm²");
            click(findChild(result, "copyResult"));
            compare(Quickshell.clipboardText, "10000");
            category.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(category, "currentValue", "volume");
            tryCompare(child("unitFrom"), "currentValue", "L");
            tryCompare(child("unitTo"), "currentValue", "mL");
            compare(result.value, "1000 mL");
            keyClick(Qt.Key_Down);
            tryCompare(category, "currentValue", "speed");
            tryCompare(child("unitFrom"), "currentValue", "kmh");
            tryCompare(child("unitTo"), "currentValue", "ms");
            typeInto("unitAmount", "36");
            compare(result.value, "10 m/s");
            category.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(category, "currentValue", "duration");
            tryCompare(child("unitFrom"), "currentValue", "h");
            tryCompare(child("unitTo"), "currentValue", "min");
            typeInto("unitAmount", "1.5");
            compare(result.value, "90 분");
            click(child("swapUnits"));
            compare(child("unitAmount").text, "1.5");
            compare(result.value, "0.025 시간");
        }
        function test_data_rate_conversion_and_reverse_are_keyboard_accessible() {
            create(toolsComponent);
            const category = child("unitCategory");
            category.forceActiveFocus(Qt.TabFocusReason);
            for (let i = 0; i < 9; ++i) keyClick(Qt.Key_Down);
            tryCompare(category, "currentValue", "data-rate");
            tryCompare(child("unitFrom"), "currentValue", "Mbps");
            tryCompare(child("unitTo"), "currentValue", "MB/s");
            typeInto("unitAmount", "100");
            const result = child("unitResult");
            compare(result.value, "12.5 MB/s");
            click(findChild(result, "copyResult"));
            compare(Quickshell.clipboardText, "12.5");
            click(child("unitReverseResult"));
            compare(child("unitAmount").text, "12.5");
            compare(result.value, "100 Mbps");
        }
        function test_copy_feedback_empty_input_and_discount_labels() {
            create(toolsComponent);
            typeInto("unitAmount", "25.4");
            click(findChild(child("unitResult"), "copyResult"));
            compare(child("toolsCopyMessage").text, "복사함 · 2.54", "copy feedback names what was copied");
            child("unitAmount").text = "";
            compare(child("unitResult").valid, false);
            compare(child("unitResult").error, "값을 입력하세요.");
            compare(findChild(child("unitResult"), "toolResultText").Accessible.role, Accessible.AlertMessage, "errors are announced (P29)");
            click(child("toolTab_ratio"));
            compare(child("toolsCopyMessage").text, "");
            const mode = child("percentMode");
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down); keyClick(Qt.Key_Down);
            compare(mode.currentValue, "discount");
            compare(child("percentBase").label, "원래 값");
            compare(child("percentAmount").label, "할인율 (%)");
            typeInto("percentBase", "200"); typeInto("percentAmount", "25");
            compare(child("percentResult").value, "150");
        }
        function test_text_count_korean_emoji_and_copy() {
            create(toolsComponent);
            click(child("toolTab_text"));
            compare(sampleState.toolTab, "text");
            const result = child("textCountResult");
            compare(result.valid, false);
            compare(findChild(result, "toolResultText").Accessible.role, Accessible.AlertMessage);
            child("textCountInput").text = "안녕 하세요\n👨‍👩‍👧‍👦";
            compare(result.valid, true);
            compare(result.value, "8자");
            verify(result.detail.indexOf("공백 제외 6자") >= 0, result.detail);
            verify(result.detail.indexOf("단어 3개") >= 0, result.detail);
            verify(result.detail.indexOf("2줄") >= 0, result.detail);
            click(findChild(result, "copyResult"));
            compare(child("toolsCopyMessage").text, "복사함 · 8");
        }
        function test_text_cleanup_preview_is_explicit_non_destructive_and_current() {
            create(toolsComponent, {width: 300, height: 500});
            click(child("toolTab_text"));
            const input = child("textCountInput");
            const mode = child("textTransformMode");
            const preview = child("textTransformPreview");
            const copy = child("textTransformCopy");
            const original = "앞 abc 끝\nabc";
            input.text = original;
            input.select(2, 5);
            tryVerify(() => preview.enabled);
            verify(preview.width >= 48 && preview.height >= 48);
            verify(mode.height >= 48);
            verify(!copy.enabled);
            Quickshell.clipboardText = "기존";
            click(preview);
            compare(child("textTransformResult").text, "ABC");
            compare(input.text, original);
            compare(Quickshell.clipboardText, "기존");
            tryVerify(() => copy.enabled);
            copy.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText, "ABC");
            compare(input.text, original);
            input.select(0, 1);
            tryVerify(() => !copy.enabled);
            compare(Quickshell.clipboardText, "ABC");
            input.deselect();
            input.text = "b\nA\nb\n";
            mode.currentIndex = 4;
            click(preview);
            compare(child("textTransformResult").text, "b\nA\n");
            mode.currentIndex = 5;
            tryVerify(() => !copy.enabled);
            click(preview);
            compare(child("textTransformResult").text, "A\nb\nb\n");
            input.text = "frame10\nframe2\nframe02\n";
            mode.currentIndex = 8;
            click(preview);
            compare(child("textTransformResult").text, "frame2\nframe02\nframe10\n");
            compare(input.text, "frame10\nframe2\nframe02\n");
            input.text = " \n\t";
            mode.currentIndex = 3;
            click(preview);
            compare(child("textTransformResult").text, "");
            verify(!copy.enabled);
            input.text = "unchanged";
            mode.currentIndex = 0;
            click(preview);
            verify(copy.enabled);
            click(child("toolTab_units"));
            tryVerify(() => !copy.enabled);
            click(child("toolTab_text"));
            verify(!copy.enabled);
            compare(input.text, "unchanged");
        }

        function test_text_count_keyboard_focus_and_clear() {
            create(toolsComponent, {width: 300, height: 500});
            click(child("toolTab_text"));
            const input = child("textCountInput");
            input.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_A); keyClick(Qt.Key_B);
            compare(input.text, "ab");
            keyClick(Qt.Key_Tab);
            verify(!input.activeFocus, "Tab leaves the text area");
            const clear = child("textCountClear");
            verify(clear.width >= 48 && clear.height >= 48);
            click(clear);
            compare(input.text, "");
            compare(child("textCountResult").valid, false);
        }
        function test_text_count_selection_keeps_total_and_copies_selected_count() {
            create(toolsComponent, {width: 300, height: 500});
            click(child("toolTab_text"));
            const input = child("textCountInput");
            const total = child("textCountResult");
            const selection = child("textSelectionResult");
            const selectedText = "한글\n👨‍👩‍👧‍👦";
            const original = "앞 " + selectedText + " 끝";
            input.text = original;
            compare(total.value, "8자");
            verify(!selection.visible);
            input.forceActiveFocus(Qt.TabFocusReason);
            input.select(2, 2 + selectedText.length);
            tryVerify(() => selection.visible && selection.valid);
            compare(selection.value, "4자");
            verify(selection.detail.includes("공백 제외 3자"));
            verify(selection.detail.includes("단어 2개"));
            verify(selection.detail.includes("2줄"));
            verify(selection.detail.includes("32바이트"));
            compare(total.value, "8자");
            const selectedCopy = findChild(selection, "copyResult");
            click(selectedCopy);
            compare(Quickshell.clipboardText, "4");
            compare(input.text, original);
            compare(input.selectionStart, 2);
            compare(input.selectionEnd, 2 + selectedText.length);
            compare(total.value, "8자");
            click(findChild(total, "copyResult"));
            compare(Quickshell.clipboardText, "8");
            input.forceActiveFocus(Qt.TabFocusReason);
            input.deselect();
            verify(!selection.visible && !selection.valid);
            compare(total.value, "8자");
            input.cursorPosition = 0;
            keyClick(Qt.Key_Right, Qt.ShiftModifier);
            tryVerify(() => selection.visible);
            compare(selection.value, "1자");
            input.text = "";
            verify(!selection.visible && !total.valid);
        }
        function test_text_count_whitespace_does_not_merge_separate_graphemes() {
            create(toolsComponent);
            click(child("toolTab_text"));
            const input = child("textCountInput");
            const total = child("textCountResult");
            const selection = child("textSelectionResult");
            input.text = "🇰 🇷\nᄒ ᅡ ᆫ";
            compare(total.value,"9자");
            verify(total.detail.includes("공백 제외 5자"));
            input.select(0,5);
            verify(selection.visible);
            compare(selection.value,"3자");
            verify(selection.detail.includes("공백 제외 2자"));
            compare(total.value,"9자");
            click(findChild(selection,"copyResult"));
            compare(Quickshell.clipboardText,"3");
            compare(input.text,"🇰 🇷\nᄒ ᅡ ᆫ");
        }

        function test_text_actions_reject_replaced_and_restored_input() {
            create(toolsComponent, {width: 350, height: 600});
            click(child("toolTab_text"));
            const input = child("textCountInput");
            const clear = child("textCountClear");
            const tool = toolPage(input);
            input.text = "first";
            clear.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(clear));
            mousePress(clear);
            input.text = "second";
            input.text = "first";
            mouseRelease(clear);
            compare(input.text, "first");
            verify(!child("textCountRestore").visible);
            click(clear);
            compare(input.text, "");
            click(child("textCountRestore"));
            compare(input.text, "first");
            const preview = child("textTransformPreview");
            click(preview);
            const old = tool.actionIntent();
            input.text = "second";
            verify(tool.previewTransform(tool.actionIntent()));
            Quickshell.clipboardText = "기존";
            verify(!tool.copyTransform(old));
            compare(Quickshell.clipboardText, "기존");
            verify(tool.copyTransform(tool.actionIntent()));
            compare(Quickshell.clipboardText, "SECOND");
            const pending = tool.actionIntent();
            tool.visible = false;
            tool.visible = true;
            verify(!tool.clearInput(pending));
            compare(input.text, "second");
        }
        function test_text_count_clear_undo_and_new_input_invalidates_restore() {
            create(toolsComponent, {width: 300, height: 500});
            click(child("toolTab_text"));
            const input = child("textCountInput");
            const clear = child("textCountClear");
            const restore = child("textCountRestore");
            const result = child("textCountResult");
            const original = "한글과 이모지 👨‍👩‍👧‍👦\n두 번째 줄";
            input.text = original;
            input.cursorPosition = 2;
            const count = result.value;
            const detail = result.detail;
            verify(!restore.visible);
            clear.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(input.text, "");
            verify(!result.valid);
            verify(input.activeFocus);
            tryVerify(() => restore.visible && restore.width >= 48 && restore.height >= 48);
            restore.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(input.text, original);
            compare(input.cursorPosition, 2);
            compare(result.value, count);
            compare(result.detail, detail);
            verify(input.activeFocus && !restore.visible);
            click(clear);
            input.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_A);
            compare(input.text, "a");
            verify(!restore.visible);
            input.clear();
            verify(!restore.visible, "new input invalidates the previous clear");
            input.text = "다른 글";
            click(clear);
            verify(restore.visible);
            click(child("toolTab_units"));
            click(child("toolTab_text"));
            verify(!restore.visible, "leaving the tool discards its one-step restore");
            compare(input.text, "");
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
        function test_ratio_fit_bounds_upscale_and_independent_inputs() {
            create(toolsComponent);
            click(child("toolTab_ratio"));
            const mode = child("ratioAxis"), result = child("ratioResult");
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down); keyClick(Qt.Key_Down);
            tryCompare(mode,"currentValue","fit");
            compare(result.value,"1024 × 576 px");
            verify(result.detail.includes("가로 기준"));
            typeInto("ratioWidth","480"); typeInto("ratioHeight","640");
            compare(result.value,"480 × 640 px");
            verify(result.detail.includes("원본 유지"));
            click(child("ratioAllowUpscale"));
            compare(result.value,"768 × 1024 px");
            verify(result.detail.includes("세로 기준"));
            typeInto("ratioMaxWidth","300"); typeInto("ratioMaxHeight","500");
            compare(result.value,"300 × 400 px");
            click(findChild(result,"copyResult"));
            compare(Quickshell.clipboardText,"300 × 400");
            typeInto("ratioMaxHeight","0");
            verify(!result.valid);
            verify(!findChild(result,"copyResult").visible);
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Up); keyClick(Qt.Key_Up);
            tryCompare(mode,"currentValue","width");
            compare(child("ratioTarget").text,"1280");
            compare(result.value,"1280 × 1707 px");
            keyClick(Qt.Key_Down); keyClick(Qt.Key_Down);
            tryCompare(mode,"currentValue","fit");
            compare(child("ratioMaxWidth").text,"300");
            compare(child("ratioMaxHeight").text,"0");
            verify(!result.valid);
            typeInto("ratioMaxHeight","500");
            widget.width = 300; widget.height = 240;
            const copy = findChild(result,"copyResult");
            copy.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(copy));
            verify(copy.width >= 48 && copy.height >= 48);
            keyClick(Qt.Key_Space);
            compare(Quickshell.clipboardText,"300 × 400");
        }
        function test_ratio_percentage_scales_both_axes_and_preserves_inputs() {
            create(toolsComponent);
            click(child("toolTab_ratio"));
            const mode = child("ratioAxis"), result = child("ratioResult");
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down); keyClick(Qt.Key_Down); keyClick(Qt.Key_Down);
            tryCompare(mode, "currentValue", "scale");
            compare(result.value, "960 × 540 px");
            verify(result.detail.includes("전체 픽셀: 518,400 px · 원본 25%"));
            typeInto("ratioScale", "125");
            compare(result.value, "2400 × 1350 px");
            verify(result.detail.includes("3,240,000 px · 원본 156.25%"));
            click(findChild(result, "copyResult"));
            compare(Quickshell.clipboardText, "2400 × 1350");
            typeInto("ratioWidth", "3"); typeInto("ratioHeight", "5");
            typeInto("ratioScale", "50");
            compare(result.value, "2 × 3 px");
            verify(result.detail.includes("1.5 × 2.5"));
            verify(result.detail.includes("6 px · 원본 40%"));
            verify(result.detail.includes("반올림"));
            typeInto("ratioScale", "0");
            verify(!result.valid);
            verify(!findChild(result, "copyResult").visible);
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Up); keyClick(Qt.Key_Up); keyClick(Qt.Key_Up);
            tryCompare(mode, "currentValue", "width");
            compare(child("ratioTarget").text, "1280");
            keyClick(Qt.Key_Down); keyClick(Qt.Key_Down); keyClick(Qt.Key_Down);
            tryCompare(mode, "currentValue", "scale");
            compare(child("ratioScale").text, "0");
            verify(!result.valid);
            typeInto("ratioScale", "50");
            widget.width = 300; widget.height = 240;
            const copy = findChild(result, "copyResult");
            copy.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(copy));
            verify(copy.width >= 48 && copy.height >= 48);
            keyClick(Qt.Key_Space);
            compare(Quickshell.clipboardText, "2 × 3");
        }
        function test_ratio_texture_memory_uses_output_and_preserves_copy() {
            create(toolsComponent,{width:600,height:820});
            click(child("toolTab_ratio"));
            typeInto("ratioWidth","4096"); typeInto("ratioHeight","4096");
            typeInto("ratioTarget","4096");
            click(child("ratioTextureToggle"));
            const result=child("textureResult");
            compare(result.value,"64 MiB");
            click(child("textureMipmaps"));
            compare(result.value,"85.33 MiB");
            compare(result.copyValue,"89478484");
            typeInto("textureCount","2");
            compare(result.copyValue,"178956968");
            const bits=child("textureBits");
            bits.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(bits,"currentValue","16");
            compare(result.copyValue,"357913936");
            typeInto("ratioTarget","2048");
            compare(result.copyValue,"89478480");
            widget.width=300; widget.height=320;
            const copy=findChild(result,"copyResult");
            copy.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(copy));
            verify(copy.width>=48 && copy.height>=48);
            keyClick(Qt.Key_Space);
            compare(Quickshell.clipboardText,"89478480");
            typeInto("textureCount","0");
            verify(!result.valid && !copy.visible);
            click(child("ratioTextureToggle"));
            verify(!result.visible);
            compare(child("ratioResult").copyValue,"2048 × 2048");
        }
        function test_ratio_block_texture_mip_tail_and_copy() {
            create(toolsComponent,{width:600,height:820});
            click(child("toolTab_ratio"));
            typeInto("ratioWidth","5"); typeInto("ratioHeight","7"); typeInto("ratioTarget","5");
            click(child("ratioTextureToggle"));
            const format=child("textureFormat"), result=child("textureResult");
            compare(result.copyValue,"140");
            format.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(format,"currentValue","bc1");
            compare(result.copyValue,"32");
            verify(!child("textureChannels").visible && !child("textureBits").visible);
            click(child("textureMipmaps"));
            compare(result.copyValue,"48");
            typeInto("textureCount","2");
            compare(result.copyValue,"96");
            widget.width=300; widget.height=320;
            const copy=findChild(result,"copyResult");
            copy.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(()=>fullyVisible(copy));
            keyClick(Qt.Key_Space);
            compare(Quickshell.clipboardText,"96");
            format.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Up);
            tryCompare(format,"currentValue","raw");
            verify(child("textureChannels").visible && child("textureBits").visible);
            compare(result.copyValue,"336");
        }
        function test_ratio_cube_and_volume_texture_payload() {
            create(toolsComponent,{width:600,height:820});
            click(child("toolTab_ratio"));
            typeInto("ratioWidth","4"); typeInto("ratioHeight","4"); typeInto("ratioTarget","4");
            click(child("ratioTextureToggle"));
            const kind=child("textureKind"), result=child("textureResult");
            compare(result.copyValue,"64");
            kind.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(kind,"currentValue","cube");
            compare(result.copyValue,"384");
            click(child("textureMipmaps"));
            compare(result.copyValue,"504");
            typeInto("textureCount","2");
            compare(result.copyValue,"1008");
            typeInto("ratioHeight","5");
            verify(!result.valid);
            typeInto("ratioHeight","4");
            kind.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(kind,"currentValue","volume");
            verify(!child("textureFormat").visible);
            typeInto("textureDepth","4");
            compare(result.copyValue,"584");
            typeInto("textureDepth","0");
            verify(!result.valid);
            typeInto("textureDepth","4");
            kind.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Up);
            keyClick(Qt.Key_Up);
            tryCompare(kind,"currentValue","2d");
            compare(result.copyValue,"168");
        }
        function test_ratio_center_crop_exact_bounds_preview_and_copy() {
            create(toolsComponent,{width:600,height:820});
            click(child("toolTab_ratio"));
            const mode = child("ratioAxis"), result = child("ratioResult");
            mode.forceActiveFocus(Qt.TabFocusReason);
            for (let i=0; i<4; i++) keyClick(Qt.Key_Down);
            tryCompare(mode,"currentValue","crop");
            compare(result.value,"1080 × 1080 px");
            verify(result.detail.includes("왼쪽 420"));
            const area = child("ratioCropArea");
            verify(Math.abs(area.width-area.height)<0.01);
            const copy = child("ratioCopyCropCoordinates");
            click(copy);
            compare(Quickshell.clipboardText,"x=420, y=0, w=1080, h=1080");
            click(child("ratioCropPreset_9_16"));
            compare(result.value,"603 × 1072 px");
            verify(result.detail.includes("오른쪽 659"));
            click(copy);
            compare(Quickshell.clipboardText,"x=658, y=4, w=603, h=1072");
            typeInto("ratioCropWidth","0");
            verify(!result.valid && !copy.visible && !child("ratioCropPreview").visible);
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Up);
            tryCompare(mode,"currentValue","scale");
            compare(result.value,"960 × 540 px");
            keyClick(Qt.Key_Down);
            tryCompare(mode,"currentValue","crop");
            compare(child("ratioCropWidth").text,"0");
            typeInto("ratioCropWidth","9");
            widget.width=300; widget.height=240;
            copy.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(copy));
            verify(copy.width>=48 && copy.height>=48);
            keyClick(Qt.Key_Space);
            compare(Quickshell.clipboardText,"x=658, y=4, w=603, h=1072");
        }
        function test_ratio_preview_common_scale_and_coordinate_press_intent() {
            create(toolsComponent,{width:600,height:820});
            click(child("toolTab_ratio"));
            const source = child("ratioPreviewSource");
            const output = child("ratioPreviewOutput");
            verify(source && output);
            tryVerify(() => source.width > 0 && output.width > 0);
            fuzzyCompare(output.width/source.width,1280/1920,0.001);
            const mode = child("ratioAxis");
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down); keyClick(Qt.Key_Down);
            tryCompare(mode,"currentValue","fit");
            const bounds = child("ratioFitBounds");
            verify(bounds.visible && output.width <= bounds.width+0.001 && output.height <= bounds.height+0.001);
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down); keyClick(Qt.Key_Down);
            tryCompare(mode,"currentValue","crop");
            const copy = child("ratioCopyCropCoordinates");
            copy.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(copy));
            Quickshell.clipboardText = "previous";
            mousePress(copy,copy.width/2,copy.height/2);
            child("ratioCropWidth").text = "4";
            child("ratioCropHeight").text = "3";
            child("ratioCropWidth").text = "1";
            child("ratioCropHeight").text = "1";
            mouseRelease(copy,copy.width/2,copy.height/2);
            compare(Quickshell.clipboardText,"previous");
            click(copy);
            compare(Quickshell.clipboardText,"x=420, y=0, w=1080, h=1080");
            child("ratioWidth").text="10000000";
            child("ratioHeight").text="1";
            child("ratioCropWidth").text="10000000";
            child("ratioCropHeight").text="1";
            verify(child("ratioResult").valid);
            verify(!child("ratioCropArea").visible);
            verify(child("ratioCropPreview").Accessible.name.includes("10000000 × 1"));
        }
        function test_copied_css_color_codes_round_trip_in_both_fields() {
            create(toolsComponent);
            click(child("toolTab_color"));
            const front = child("colorForeground");
            const back = child("colorBackground");
            front.text = "#123456";
            click(child("copyColorHSL"));
            const copiedHsl = Quickshell.clipboardText;
            front.text = copiedHsl;
            verify(child("colorPreview").visible);
            verify(child("colorSourceCodes").text.startsWith("#123456"));
            click(child("copyColorRGB"));
            const copiedRgb = Quickshell.clipboardText;
            back.text = copiedRgb;
            compare(child("colorContrast").text, "대비 1.00:1");
            front.text = "RGB(0 0 0)";
            back.text = "hsl(0, 0%, 100%)";
            compare(child("colorContrast").text, "대비 21.00:1");
            selectColorMode(1);
            compare(child("colorRed").text, "0");
            selectColorMode(0);
            compare(front.text, "#000000");
            front.text = "rgba(0, 0, 0, 0.5)";
            verify(!child("colorPreview").visible);
            verify(!child("copyColorHEX").enabled);
            compare(child("colorOpacity").text, "100");
            front.text = "rgb(0, 0, 0)";
            back.text = "rgb(255 255 255 / 0.5)";
            verify(!child("colorPreview").visible);
            verify(child("copyColorHEX").enabled);
            verify(!child("copyColorComposite").enabled);
            back.text = "#fff";
            compare(child("colorContrast").text, "대비 21.00:1");
        }
        function test_color_held_copy_cannot_retarget_and_unrelated_inputs_do_not_cancel() {
            create(toolsComponent);
            click(child("toolTab_color"));
            const front=child("colorForeground"),back=child("colorBackground"),alpha=child("colorOpacity");
            front.text="#123456"; back.text="#FFFFFF"; alpha.text="50";
            const hex=child("copyColorHEX"), composite=child("copyColorComposite");
            Quickshell.clipboardText="sentinel";
            hex.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            verify(hex.armed);
            front.text="#654321"; front.text="#123456";
            keyRelease(Qt.Key_Space);
            compare(Quickshell.clipboardText,"sentinel");
            keyPress(Qt.Key_Space);
            back.text="#EEEEEE"; alpha.text="60";
            keyRelease(Qt.Key_Space);
            compare(Quickshell.clipboardText,"#123456");
            composite.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            verify(composite.armed);
            back.text="#FFFFFF";
            keyRelease(Qt.Key_Space);
            compare(Quickshell.clipboardText,"#123456");
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText,child("colorComposite").text.split(" ").pop());
        }
        function test_color_normalized_linear_channels_independent_and_copy() {
            create(toolsComponent,{width:300,height:320});
            click(child("toolTab_color"));
            typeInto("colorForeground","#808080");
            const toggle=child("colorChannelsToggle");
            toggle.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(toggle));
            keyClick(Qt.Key_Return);
            const normalized=child("colorNormalizedResult");
            const linear=child("colorLinearResult");
            compare(normalized.value,"0.50196078, 0.50196078, 0.50196078");
            compare(linear.value,"0.21586050, 0.21586050, 0.21586050");
            const copyLinear=findChild(linear,"copyResult");
            compare(copyLinear.Accessible.name,"선형 sRGB 값 복사");
            compare(findChild(normalized,"copyResult").Accessible.name,"sRGB 0~1 값 복사");
            copyLinear.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(copyLinear));
            verify(copyLinear.width>=48 && copyLinear.height>=48);
            keyClick(Qt.Key_Space);
            compare(Quickshell.clipboardText,"0.21586050, 0.21586050, 0.21586050");
            typeInto("colorBackground","oops");
            typeInto("colorOpacity","101");
            verify(linear.valid && normalized.valid);
            selectColorMode(1);
            compare(linear.value,"0.21586050, 0.21586050, 0.21586050");
            typeInto("colorRed","256");
            verify(!linear.valid && !normalized.valid && !copyLinear.visible);
            typeInto("colorRed","255");
            compare(linear.value,"1.00000000, 0.21586050, 0.21586050");
            const copyNormalized=findChild(normalized,"copyResult");
            copyNormalized.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(copyNormalized));
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText,"1.00000000, 0.50196078, 0.50196078");
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(!linear.visible && !normalized.visible);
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
        function test_color_hsl_roundtrip_editing_and_invalid_mode_switch() {
            create(toolsComponent);
            click(child("toolTab_color"));
            for (const hex of ["#123456", "#493239", "#808080", "#0100FE"]) {
                typeInto("colorForeground", hex);
                selectColorMode(2);
                compare(child("colorSourceCodes").text.split("\n")[0], hex);
                selectColorMode(0);
                compare(child("colorForeground").text, hex);
            }
            typeInto("colorForeground", "#123456");
            selectColorMode(2);
            verify(child("colorSaturation").text.startsWith("65.3846"));
            verify(child("colorLightness").text.startsWith("20.3921"));
            typeInto("colorHue", "-120");
            typeInto("colorSaturation", "100");
            typeInto("colorLightness", "50");
            click(child("copyColorHEX"));
            compare(Quickshell.clipboardText, "#0000FF");
            typeInto("colorSaturation", "101");
            compare(child("colorPreview").visible, false);
            compare(child("copyColorHEX").enabled, false);
            selectColorMode(1);
            compare(child("colorRed").text, "");
            compare(child("colorGreen").text, "");
            compare(child("colorBlue").text, "");
            compare(child("copyColorHEX").enabled, false);
            typeInto("colorRed", "10"); typeInto("colorGreen", "20"); typeInto("colorBlue", "30");
            verify(child("colorSourceCodes").text.startsWith("#0A141E"));
        }
        function test_color_opacity_preview_composition_and_copy_contracts() {
            create(toolsComponent);
            click(child("toolTab_color"));
            typeInto("colorForeground", "#000"); typeInto("colorBackground", "#fff");
            typeInto("colorOpacity", "50");
            compare(child("colorContrast").text, "대비 3.98:1");
            fuzzyCompare(child("colorPreviewText").color.r, 128 / 255, 0.0001);
            fuzzyCompare(child("colorPreviewText").color.g, 128 / 255, 0.0001);
            fuzzyCompare(child("colorPreviewText").color.b, 128 / 255, 0.0001);
            verify(child("colorComposite").text.includes("#808080"));
            click(child("copyColorRGBA"));
            compare(Quickshell.clipboardText, "rgba(0, 0, 0, 0.5)");
            click(child("copyColorHEX"));
            compare(Quickshell.clipboardText, "#000000");
            click(child("copyColorRGB"));
            compare(Quickshell.clipboardText, "rgb(0, 0, 0)");
            click(child("copyColorComposite"));
            compare(Quickshell.clipboardText, "#808080");
            typeInto("colorOpacity", "0");
            compare(child("colorContrast").text, "대비 1.00:1");
            fuzzyCompare(child("colorPreviewText").color.r, 1, 0.0001);
            fuzzyCompare(child("colorPreviewText").color.g, 1, 0.0001);
            fuzzyCompare(child("colorPreviewText").color.b, 1, 0.0001);
            typeInto("colorOpacity", "101");
            compare(child("colorPreview").visible, false);
            compare(child("copyColorRGBA").enabled, false);
            compare(child("copyColorComposite").enabled, false);
            compare(child("copyColorHEX").enabled, true);
            compare(Quickshell.clipboardText, "#808080");
            typeInto("colorOpacity", "25.5");
            typeInto("colorBackground", "#fff8");
            compare(child("colorPreview").visible, false);
            compare(child("copyColorComposite").enabled, false);
            // Original RGBA is independent of the chosen background.
            click(child("copyColorRGBA"));
            compare(Quickshell.clipboardText, "rgba(0, 0, 0, 0.255)");
        }
        function test_color_preview_discloses_quantized_contrast_and_matches_swatches() {
            create(toolsComponent,{width:300,height:320});
            click(child("toolTab_color"));
            typeInto("colorForeground","#000");
            typeInto("colorBackground","#fff");
            typeInto("colorOpacity","41.62");
            const warning=child("colorPreviewContrast");
            verify(warning.visible);
            verify(warning.text.includes("큰 글자 AA 미달"));
            verify(warning.text.includes("판정은 수학적 합성값과 다릅니다"));
            verify(child("colorContrastLevels").text.includes("큰 글자 AA 충족"));
            compare(child("colorPreviewText").color, child("colorPreviewNormalText").color);
            compare(child("colorPreviewText").color, child("colorSwatchComposite").color);
            fuzzyCompare(child("colorSwatchComposite").color.r,149/255,0.0001);
            fuzzyCompare(child("colorSwatchSource").color.r,0,0.0001);
            fuzzyCompare(child("colorSwatchBackground").color.r,1,0.0001);
            click(child("copyColorComposite"));
            compare(Quickshell.clipboardText,"#959595");
            typeInto("colorOpacity","100");
            verify(!warning.visible);
            typeInto("colorBackground","oops");
            verify(!child("colorSwatchGrid").visible);
            verify(!child("copyColorComposite").enabled);
            verify(child("copyColorHEX").enabled);
        }
        function test_color_rounded_boundary_is_explained_without_passing() {
            create(toolsComponent);
            click(child("toolTab_color"));
            typeInto("colorForeground", "#008580"); typeInto("colorBackground", "#fff");
            compare(child("colorContrast").text, "대비 4.50:1");
            const notice = child("colorRoundingNotice");
            compare(notice.visible, true);
            verify(notice.text.includes("4.5:1 미만"));
            verify(child("colorContrastLevels").text.includes("일반 글자 AA 미달"));
            typeInto("colorOpacity", "50");
            compare(notice.visible, false);
            typeInto("colorForeground", "oops");
            compare(notice.visible, false);
        }
        function test_color_contrast_suggestion_applies_in_every_input_mode_data() {
            return [{tag: "hex", mode: 0}, {tag: "rgb", mode: 1}, {tag: "hsl", mode: 2}];
        }
        function test_color_contrast_suggestion_applies_in_every_input_mode(row) {
            create(toolsComponent, {width: 300, height: 320});
            click(child("toolTab_color"));
            typeInto("colorForeground", "#777");
            typeInto("colorBackground", "#fff");
            selectColorMode(row.mode);
            const notice = child("colorContrastSuggestion");
            const apply = child("applyColorContrastSuggestion");
            verify(notice.visible);
            verify(notice.text.includes("#767676") && notice.text.includes("4.54:1"));
            verify(child("colorSourceCodes").text.startsWith("#777777"), "recommendation must not silently change the color");
            apply.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(apply));
            verify(apply.width >= 48 && apply.height >= 48);
            keyClick(Qt.Key_Return);
            verify(child("colorSourceCodes").text.startsWith("#767676"));
            verify(child("colorContrastLevels").text.includes("일반 글자 AA 충족"));
            compare(child("colorMode").currentIndex, row.mode);
            compare(child("colorBackground").text, "#fff", "the background stays exactly as typed");
            compare(child("colorOpacity").text, "100");
            verify(!apply.visible);
            tryVerify(() => child(["colorForeground", "colorRed", "colorHue"][row.mode]).activeFocus);
        }
        function test_color_contrast_suggestion_does_not_change_opacity_or_fake_a_pass() {
            create(toolsComponent);
            click(child("toolTab_color"));
            typeInto("colorForeground", "#000"); typeInto("colorBackground", "#fff");
            typeInto("colorOpacity", "50");
            const notice = child("colorContrastSuggestion");
            const apply = child("applyColorContrastSuggestion");
            verify(notice.visible && notice.text.includes("불투명도를 높여"));
            verify(!apply.visible);
            compare(child("colorOpacity").text, "50");
            typeInto("colorOpacity", "100");
            verify(!notice.visible);
            typeInto("colorForeground", "oops");
            verify(!notice.visible && !apply.visible);
        }
        function test_color_hsl_narrow_short_keyboard_reaches_composite_copy() {
            create(toolsComponent, {width: 300, height: 140});
            click(child("toolTab_color"));
            selectColorMode(2);
            typeInto("colorOpacity", "25");
            child("colorHue").forceActiveFocus(Qt.TabFocusReason);
            const names = ["colorHue", "colorSaturation", "colorLightness", "colorOpacity", "colorBackground",
                "copyColorHEX", "copyColorRGB", "copyColorHSL", "copyColorRGBA", "copyColorComposite"];
            const visited = {};
            const last = child("copyColorComposite");
            let reached = false;
            for (let i = 0; i < 30; i++) {
                wait(5);
                for (const name of names) {
                    const item = child(name);
                    if (item.activeFocus) {
                        visited[name] = true;
                        const mapped = item.mapToItem(widget, 0, 0);
                        verify(mapped.y >= 0 && mapped.y + item.height <= widget.height + 1, name + " stays visible");
                        verify(item.width >= 48 && item.height >= 48, name + " has a touch target");
                    }
                }
                if (last.activeFocus) { reached = true; break; }
                keyClick(Qt.Key_Tab);
            }
            verify(reached, "Composite copy is reachable with Tab on a short screen");
            for (const name of names) verify(visited[name], "Keyboard reaches " + name);
            keyClick(Qt.Key_Space);
            compare(Quickshell.clipboardText, "#D2C7C8");
        }
        function test_color_focus_tracks_pending_layout_and_viewport_changes() {
            create(toolsComponent, {width: 300, height: 240});
            click(child("toolTab_color"));
            selectColorMode(2);
            typeInto("colorSaturation", "101");
            verify(waitForPolish(widget.Window.window));
            // Valid results reappear and grow the page before the next polish.
            // Move focus in that same turn, as quick typing followed by Tab can.
            child("colorSaturation").text = "100";
            const copy = child("copyColorHEX");
            copy.forceActiveFocus(Qt.TabFocusReason);
            verify(waitForPolish(widget.Window.window));
            tryVerify(() => fullyVisible(copy), 1000,
                "Focused copy stays visible after results reappear; y=" + copy.mapToItem(widget, 0, 0).y);
            widget.height = 140;
            verify(waitForPolish(widget.Window.window));
            tryVerify(() => fullyVisible(copy), 1000, "Focused copy follows a shorter viewport");
            // Hiding a result also shifts a control that already has focus.
            child("colorOpacity").text = "101";
            verify(waitForPolish(widget.Window.window));
            tryVerify(() => fullyVisible(copy), 1000, "Focused copy follows removed result rows");
            widget.width = 240;
            verify(waitForPolish(widget.Window.window));
            tryVerify(() => fullyVisible(copy), 1000, "Focused copy follows wrapped text");
            verify(copy.activeFocus);
            keyClick(Qt.Key_Space);
            compare(Quickshell.clipboardText, "#7B0025");
        }
        function test_color_touch_scroll_survives_rotation_until_the_field_is_edited() {
            create(toolsComponent, {width: 400, height: 400});
            click(child("toolTab_color"));
            const field = child("colorForeground"), scroll = toolPage(field).scroller;
            field.forceActiveFocus(Qt.MouseFocusReason);
            settleLayout();
            const touch = touchEvent(scroll);
            touch.press(0, scroll, scroll.width - 3, scroll.height - 6).commit();
            for (let y = scroll.height - 36; y > 15; y -= 30) {
                touch.move(0, scroll, scroll.width - 3, y).commit();
                wait(15); // Gesture samples, not a layout delay.
            }
            touch.release(0, scroll, scroll.width - 3, 15).commit();
            tryVerify(() => scroll.contentY > 80);
            scroll.cancelFlick(); // Isolate rotation from any remaining inertia.
            verify(field.activeFocus);
            const before = scroll.contentY;
            widget.width = 240;
            settleLayout();
            fuzzyCompare(scroll.contentY, before, 1);
            verify(!fullyVisible(field), "A stale mouse focus does not override the view the user chose");
            keyClick(Qt.Key_End);
            keyClick(Qt.Key_Backspace);
            tryVerify(() => fullyVisible(field), 1000, "Editing the still-focused field resumes tracking");
            compare(field.text, "#49323");
        }
        function test_color_wheel_scroll_survives_resize_until_tab_navigation() {
            create(toolsComponent, {width: 400, height: 400});
            click(child("toolTab_color"));
            const field = child("colorForeground"), scroll = toolPage(field).scroller;
            field.forceActiveFocus(Qt.MouseFocusReason);
            settleLayout();
            mouseWheel(scroll, scroll.width - 3, scroll.height / 2, 0, -960, Qt.NoButton);
            tryVerify(() => scroll.contentY > 200);
            scroll.cancelFlick();
            const before = scroll.contentY;
            widget.width = 240;
            widget.height = 300;
            settleLayout();
            fuzzyCompare(scroll.contentY, before, 1);
            keyClick(Qt.Key_Tab);
            const next = child("colorOpacity");
            tryCompare(next, "activeFocus", true);
            tryVerify(() => fullyVisible(next), 1000, "Tab resumes following the newly focused control");
        }
        function test_unit_choice_arrow_resumes_tracking_after_manual_scroll() {
            create(toolsComponent, {width: 400, height: 300});
            const choice = child("unitFrom"), scroll = toolPage(choice).scroller;
            choice.forceActiveFocus(Qt.MouseFocusReason);
            settleLayout();
            // The wheel scroll is animated: wait for its effect that matters (the
            // choice leaves the view), not for the first frame past some offset,
            // which may still show the whole choice depending on frame timing.
            mouseWheel(scroll, scroll.width - 3, scroll.height / 2, 0, -960, Qt.NoButton);
            tryVerify(() => !fullyVisible(choice), 3000, "the wheel scrolls the focused choice out of view");
            scroll.cancelFlick();
            settleLayout();
            verify(choice.activeFocus, "focus stays on the choice");
            verify(!fullyVisible(choice), "focus tracking does not undo a manual scroll");
            keyClick(Qt.Key_Down);
            compare(choice.currentValue, "cm");
            tryVerify(() => fullyVisible(choice), 1000, "Choosing a unit with an arrow key resumes tracking");
        }
        function test_tabs_use_motion_and_keep_input_when_accessibility_changes() {
            sampleTheme.motionEnabled = true;
            sampleTheme.reducedMotion = false;
            sampleTheme.fades = true;
            sampleTheme.travel = 12;
            create(toolsComponent);
            child("unitAmount").text = "123";
            const units = child("toolsPane_units");
            const ratio = child("toolsPane_ratio");
            const transition = ratio.transition;
            sampleState.toolTab = "ratio";
            tryVerify(() => transition.running);
            verify(transition.poseScale < 1 && transition.poseY > 0);
            verify(units.visible && !units.enabled, "outgoing pane is painted but cannot take input");
            verify(ratio.visible && ratio.enabled);
            sampleState.toolTab = "units";
            verify(units.visible && units.enabled);
            verify(!ratio.enabled);
            sampleTheme.reducedMotion = true;
            tryCompare(transition, "running", false);
            compare(units.transition.poseScale, 1);
            compare(units.transition.poseY, 0);
            verify(!ratio.visible);
            sampleTheme.motionEnabled = false;
            sampleState.toolTab = "units";
            tryCompare(transition, "running", false);
            compare(child("unitAmount").text, "123");
        }
        function test_tabs_roving_keys_and_inputs_survive_switches() {
            create(toolsComponent);
            typeInto("unitAmount", "123");
            const tab = child("toolTab_units");
            tab.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(widget.currentTool, "ratio");
            keyClick(Qt.Key_End);
            compare(widget.currentTool, "random");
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
            click(child("moreShortcutsToggle"));
            click(child("openTools"));
            tryCompare(sampleState, "page", "tools");
            tryVerify(() => findChild(widget, "unitAmount") !== null);
            sampleState.page = "controls";
            tryVerify(() => findChild(widget, "captureScreen") !== null);
            click(child("captureScreen"));
            tryCompare(sampleState, "page", "capture");
            tryVerify(() => findChild(widget, "captureStart") !== null);
            verify(child("captureStart").enabled);
            // A capture failure reads and is announced as an error (P29).
            sampleState.captureTool.errorMessage = "캡처 도구를 실행하지 못했습니다. 다시 시도하세요.";
            const error = child("captureError");
            verify(error.visible);
            compare(error.Accessible.role, Accessible.AlertMessage);
            compare(error.color, sampleTheme.berry);
            sampleState.captureTool.errorMessage = "";
        }
        function test_surface_small_tools_all_tabs_and_escape() {
            create(surfaceComponent, {width: 300, height: 240});
            for (const tab of ["units", "ratio", "color", "date", "text", "world", "split", "random"]) {
                click(child("toolTab_" + tab));
                compare(sampleState.toolTab, tab);
            }
            // Esc leaves one layer at a time: the tools return to the control
            // center first, and the next Esc closes the sheet.
            keyClick(Qt.Key_Escape);
            compare(sampleState.page, "controls");
            widget.forceActiveFocus();
            keyClick(Qt.Key_Escape);
            compare(sampleState.page, "");
        }
        function test_night_and_reduced_motion_all_tools() {
            sampleTheme.isDark = true;
            create(toolsComponent, {width: 300, height: 500});
            for (const tab of ["units", "ratio", "color", "date", "text", "world", "split", "random"]) {
                click(child("toolTab_" + tab));
                waitForRendering(widget);
                verify(child("toolTab_" + tab).width >= 48);
            }
        }
        function resultText(name) {
            return findChild(child(name), "toolResultText");
        }
        function test_split_rounds_shares_up_and_copies_won() {
            create(toolsComponent);
            click(child("toolTab_split"));
            compare(resultText("splitResult").text, "1인당 12,500원");
            typeInto("splitTotal", "10,000");
            typeInto("splitPeople", "3");
            compare(resultText("splitResult").text, "1인당 3,334원");
            child("splitUnit").currentIndex = 1;
            compare(resultText("splitResult").text, "1인당 3,400원");
            verify(findChild(child("splitResult"), "copyResult").visible);
            const details = child("splitResult").children[0].children;
            let detail = "";
            for (const item of details) if (item.text !== undefined && item.text.indexOf("남음") >= 0) detail = item.text;
            compare(detail, "3명 × 3,400원 = 10,200원 · 올림으로 200원 남음");
            child("splitUnit").currentIndex = 2;
            compare(resultText("splitResult").text, "1인당 4,000원");
            const copy = findChild(child("splitResult"), "copyResult");
            verify(copy.width >= 48 && copy.height >= 48);
            click(copy);
            compare(Quickshell.clipboardText, "4,000원");
            // Grouping settles once editing ends.
            typeInto("splitTotal", "1234567");
            keyClick(Qt.Key_Tab);
            compare(child("splitTotal").text, "1,234,567");
        }
        function test_split_exact_allocation_and_copy() {
            create(toolsComponent, {width:300,height:600});
            click(child("toolTab_split"));
            typeInto("splitTotal","10000");
            typeInto("splitPeople","3");
            const unit = child("splitUnit");
            compare(resultText("splitResult").text,"1인당 3,334원");
            unit.forceActiveFocus(Qt.TabFocusReason);
            // Use the same closed ComboBox navigation as the world clock tests.
            for (let i = 0; i < 3; i++) keyClick(Qt.Key_Down);
            tryCompare(unit,"currentIndex",3);
            compare(resultText("splitResult").text,"3,334원 / 3,333원");
            const result=child("splitResult");
            compare(result.detail,"1명 × 3,334원 + 2명 × 3,333원 = 10,000원 · 남는 돈 없음");
            click(findChild(result,"copyResult"));
            compare(Quickshell.clipboardText,result.detail);
            typeInto("splitTotal","1");
            compare(result.value,"1원 / 0원");
            compare(result.detail,"1명 × 1원 + 2명 × 0원 = 1원 · 남는 돈 없음");
            typeInto("splitTotal","12");
            compare(result.value,"1인당 4원");
            typeInto("splitPeople","0");
            verify(!result.valid);
            verify(!findChild(result,"copyResult").visible);
            typeInto("splitPeople","3");
            unit.currentIndex=0;
            compare(result.value,"1인당 4원");
            compare(result.copyValue,"4원");
        }
        function test_split_input_errors_are_alerts() {
            create(toolsComponent);
            click(child("toolTab_split"));
            for (const [field, text, message] of [["splitPeople", "0", "인원은 1명 이상이어야 합니다."],
                    ["splitPeople", "-3", "인원은 1명 이상이어야 합니다."],
                    ["splitTotal", "", "총액을 입력하세요."],
                    ["splitTotal", "1000000000000", "총액은 1,000억 원까지 입력할 수 있습니다."]]) {
                if (text === "") {
                    child(field).forceActiveFocus(Qt.TabFocusReason);
                    keyClick(Qt.Key_A, Qt.ControlModifier);
                    keyClick(Qt.Key_Delete);
                } else {
                    typeInto(field, text);
                }
                const result = resultText("splitResult");
                compare(result.text, message);
                compare(result.Accessible.role, Accessible.AlertMessage);
                compare(result.color, sampleTheme.berry);
                verify(!findChild(child("splitResult"), "copyResult").visible);
                typeInto("splitPeople", "4");
                typeInto("splitTotal", "50000");
            }
        }
        function test_discount_both_directions() {
            create(toolsComponent);
            click(child("toolTab_split"));
            compare(resultText("discountResult").text, "최종 33,915원");
            typeInto("discountPrice", "1005");
            typeInto("discountRate", "10");
            compare(resultText("discountResult").text, "최종 904원");
            typeInto("discountRate", "120");
            compare(resultText("discountResult").text, "할인율은 0~100% 사이여야 합니다.");
            compare(resultText("discountResult").Accessible.role, Accessible.AlertMessage);
            child("discountMode").currentIndex = 1;
            verify(!child("discountRate").visible);
            verify(child("discountSale").visible);
            typeInto("discountPrice", "30,000");
            typeInto("discountSale", "20,000");
            compare(resultText("discountResult").text, "33.33% 할인");
            click(findChild(child("discountResult"), "copyResult"));
            compare(Quickshell.clipboardText, "33.33%");
            typeInto("discountSale", "40000");
            compare(resultText("discountResult").text, "판매가가 정가보다 큽니다.");
        }
        function test_tool_tabs_keep_large_names_and_physical_rtl_navigation() {
            const original = sampleTheme.typeScale;
            try {
                create(toolsComponent, {width: 310, height: 620});
                const strip = child("toolTabStrip");
                const search = child("toolTab_window-search");
                const oldWidth = search.width;
                sampleTheme.typeScale = Object.assign({}, original, {control: 36});
                tryVerify(() => search.width > oldWidth);
                verify(search.width >= search.implicitWidth - 1);
                verify(search.height >= 48);
                widget.LayoutMirroring.enabled = true;
                widget.LayoutMirroring.childrenInherit = true;
                sampleState.toolTab = "color";
                const color = child("toolTab_color");
                color.forceActiveFocus(Qt.TabFocusReason);
                tryVerify(() => strip.mirroredTabs && fullyVisible(color));
                const before = color.x;
                keyClick(Qt.Key_Left);
                compare(widget.currentTool, "date");
                const date = child("toolTab_date");
                tryVerify(() => date.activeFocus && fullyVisible(date));
                verify(date.x < before);
                keyClick(Qt.Key_Right);
                compare(widget.currentTool, "color");
                keyClick(Qt.Key_Home);
                compare(widget.currentTool, "units");
                tryVerify(() => fullyVisible(child("toolTab_units")));
                keyClick(Qt.Key_End);
                compare(widget.currentTool, "random");
                tryVerify(() => fullyVisible(child("toolTab_random")));
            } finally {
                widget.LayoutMirroring.enabled = false;
                widget.LayoutMirroring.childrenInherit = false;
                sampleTheme.typeScale = original;
            }
        }
        function test_tool_tabs_scroll_sideways_to_the_chosen_tab() {
            create(toolsComponent, {width: 240, height: 500});
            const strip = child("toolTabStrip");
            verify(strip.contentWidth > strip.width, "Six tabs do not fit 240 px without shrinking");
            verify(strip.interactive);
            for (const tab of widget.tabs) verify(child("toolTab_" + tab[0]).width >= 48);
            child("toolTab_units").forceActiveFocus(Qt.TabFocusReason);
            const lastTabId = widget.tabs[widget.tabs.length - 1][0];
            keyClick(Qt.Key_End);
            compare(widget.currentTool, lastTabId);
            verify(child("toolTab_" + lastTabId).activeFocus);
            tryVerify(() => fullyVisible(child("toolTab_" + lastTabId)), 1000, "End scrolls the last tab into view");
            verify(strip.contentX > 0);
            keyClick(Qt.Key_Home);
            compare(widget.currentTool, "units");
            tryVerify(() => fullyVisible(child("toolTab_units")), 1000, "Home scrolls back to the first tab");
            compare(strip.contentX, 0);
            // A selection made elsewhere (state restore, routing) is revealed too.
            sampleState.toolTab = "world";
            tryVerify(() => fullyVisible(child("toolTab_world")), 1000);
            widget.width = Math.ceil(strip.contentWidth) + 80;
            settleLayout();
            verify(!strip.interactive, "Tabs share a wide panel without scrolling");
            tryCompare(strip, "contentX", 0);
        }
        function withClock(utcMs, run) {
            const saved = sampleState.clock.date;
            sampleState.clock.date = new Date(utcMs);
            try { run(); } finally { sampleState.clock.date = saved; }
        }
        function test_world_clock_now_typed_time_and_copy() {
            // 2026-12-06 09:30 in Seoul, 19:30 the day before in New York.
            withClock(Date.UTC(2026, 11, 6, 0, 30), () => {
                create(toolsComponent);
                click(child("toolTab_world"));
                compare(child("worldTime_seoul").text, "09:30");
                compare(child("worldTime_newyork").text, "19:30");
                verify(child("worldRow_newyork").Accessible.name.indexOf("14시간 느림, 전날") >= 0);
                compare(child("worldHeading").text, "지금");
                verify(!child("worldUseNow").enabled);
                // The bound minute clock moves the list without a timer of its own.
                sampleState.clock.date = new Date(Date.UTC(2026, 11, 6, 0, 31));
                compare(child("worldTime_seoul").text, "09:31");

                typeInto("worldTime", "14:30");
                compare(child("worldHeading").text, "서울 오늘 14:30 기준");
                compare(child("worldTime_newyork").text, "00:30");
                verify(child("worldRow_newyork").Accessible.name.indexOf("12월 6일") >= 0);
                compare(child("worldTime_sydney").text, "16:30");
                verify(child("worldRow_sydney").Accessible.name.indexOf("2시간 빠름") >= 0);
                click(child("worldCopy"));
                verify(Quickshell.clipboardText.indexOf("서울 2026년 12월 6일 (일) 14:30 (기준) · UTC+9") === 0);
                verify(Quickshell.clipboardText.indexOf("뉴욕 2026년 12월 6일 (일) 00:30 · 14시간 느림 · UTC-5") > 0);
                verify(child("worldRow_newyork").Accessible.name.includes("UTC-5"));

                typeInto("worldTime", "25:00");
                verify(child("worldTimeError").visible);
                compare(child("worldTimeError").Accessible.role, Accessible.AlertMessage);
                verify(!child("worldCopy").enabled);
                verify(findChild(widget, "worldRow_seoul") === null);

                click(child("worldUseNow"));
                compare(child("worldTime").text, "");
                verify(!child("worldTimeError").visible);
                compare(child("worldTime_seoul").text, "09:31");
                verify(child("worldRuleNotice").visible);
            });
        }
        function test_world_clock_minute_keeps_rows_and_invalidates_held_copy() {
            withClock(Date.UTC(2026,11,6,0,30), () => {
                create(toolsComponent, {width:600,height:820});
                click(child("toolTab_world"));
                const row = child("worldRow_seoul");
                const copy = child("worldCopy");
                Quickshell.clipboardText = "unchanged";
                copy.forceActiveFocus(Qt.TabFocusReason);
                verify(waitForPolish(copy.Window.window));
                tryVerify(() => copy.enabled && fullyVisible(copy));
                mousePress(copy, copy.width / 2, copy.height / 2);
                verify(copy.pressed);
                sampleState.clock.date = new Date(Date.UTC(2026,11,6,0,31));
                compare(child("worldRow_seoul"), row);
                compare(child("worldTime_seoul").text, "09:31");
                mouseRelease(copy, copy.width / 2, copy.height / 2);
                compare(Quickshell.clipboardText, "unchanged");
                compare(copy.text, "다시 복사");
                click(copy);
                verify(Quickshell.clipboardText.includes("09:31"));
                compare(copy.text, "복사");
                typeInto("worldTime", "14:30");
                const typedRow = child("worldRow_seoul");
                copy.forceActiveFocus(Qt.TabFocusReason);
                verify(waitForPolish(copy.Window.window));
                tryVerify(() => copy.enabled && fullyVisible(copy));
                mousePress(copy, copy.width / 2, copy.height / 2);
                verify(copy.pressed);
                sampleState.clock.date = new Date(Date.UTC(2026,11,6,0,32));
                compare(child("worldRow_seoul"), typedRow);
                mouseRelease(copy, copy.width / 2, copy.height / 2);
                verify(Quickshell.clipboardText.includes("14:30"), "unchanged typed conversion remains valid");
                widget.width = 180;
                tryVerify(() => typedRow.columns === 1);
                compare(child("worldTime_seoul").text, "14:30");
                verify(child("worldTime_seoul").width <= typedRow.width + 1);
                verify(child("worldTime_seoul").contentWidth <= child("worldTime_seoul").width + 1);
            });
        }
        function test_world_clock_common_time_phrases() {
            withClock(Date.UTC(2026,11,6,0,30), () => {
                create(toolsComponent, {width:600,height:820});
                click(child("toolTab_world"));
                const field = child("worldTime");
                field.text = "오후 ２시 반";
                compare(child("worldHeading").text, "서울 오늘 14:30 기준");
                compare(child("worldTime_newyork").text, "00:30");
                click(child("worldCopy"));
                verify(Quickshell.clipboardText.includes("뉴욕 2026년 12월 6일 (일) 00:30"));
                field.text = "자정";
                compare(child("worldTime_seoul").text, "00:00");
                field.text = "정오";
                compare(child("worldTime_seoul").text, "12:00");
                field.text = "오후 13시 반";
                verify(child("worldTimeError").visible);
                verify(!child("worldCopy").enabled);
            });
        }
        function test_world_clock_repeated_hour_choice_and_copy() {
            withClock(Date.UTC(2026, 10, 1, 12), () => {
                create(toolsComponent, {width: 600, height: 820});
                click(child("toolTab_world"));
                const base = child("worldBaseCity");
                base.forceActiveFocus(Qt.TabFocusReason);
                for (let i = 0; i < 10; i++) keyClick(Qt.Key_Down);
                compare(base.currentValue, "newyork");
                typeInto("worldTime", "01:30");
                const choice = child("worldOccurrence");
                tryVerify(() => choice.visible);
                compare(choice.currentIndex, 0);
                compare(child("worldTime_seoul").text, "14:30");
                verify(child("worldHeading").text.endsWith("UTC-4"));
                choice.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Down);
                compare(choice.currentIndex, 1);
                compare(child("worldTime_newyork").text, "01:30");
                compare(child("worldTime_seoul").text, "15:30");
                verify(child("worldHeading").text.endsWith("UTC-5"));
                click(child("worldCopy"));
                verify(Quickshell.clipboardText.startsWith("기준 시각: UTC-5\n"));
                sampleState.clock.date = new Date(Date.UTC(2026, 10, 1, 12, 1));
                compare(choice.currentIndex, 1, "minute tick must not reset choice");
                typeInto("worldTime", "02:30");
                verify(!choice.visible);
                typeInto("worldTime", "01:30");
                tryVerify(() => choice.visible);
                compare(choice.currentIndex, 0, "new input defaults to first occurrence");
                compare(child("worldTime_seoul").text, "14:30");
            });
        }
        function test_world_clock_destination_repeat_copy_is_unambiguous() {
            withClock(Date.UTC(2026,10,1,5,30), () => {
                create(toolsComponent, {width:600,height:820});
                click(child("toolTab_world"));
                compare(child("worldTime_newyork").text, "01:30");
                verify(!child("worldOccurrence").visible);
                verify(child("worldRow_newyork").Accessible.name.includes("UTC-4"));
                click(child("worldCopy"));
                verify(Quickshell.clipboardText.includes("뉴욕 2026년 11월 1일 (일) 01:30 · 13시간 느림 · UTC-4"));
                sampleState.clock.date = new Date(Date.UTC(2026,10,1,6,30));
                compare(child("worldTime_newyork").text, "01:30");
                verify(child("worldRow_newyork").Accessible.name.includes("UTC-5"));
                click(child("worldCopy"));
                verify(Quickshell.clipboardText.includes("뉴욕 2026년 11월 1일 (일) 01:30 · 14시간 느림 · UTC-5"));
            });
        }
        function test_world_clock_explicit_date_and_year_crossing() {
            withClock(Date.UTC(2026,11,6,0,30), () => {
                create(toolsComponent,{width:600,height:820});
                click(child("toolTab_world"));
                typeInto("worldDate","2027-01-01");
                verify(child("worldTimeError").visible);
                verify(!child("worldCopy").enabled);
                typeInto("worldTime","00:30");
                compare(child("worldHeading").text,"서울 2027-01-01 00:30 기준");
                compare(child("worldTime_newyork").text,"10:30");
                verify(child("worldRow_newyork").Accessible.name.includes("2026년 12월 31일"));
                click(child("worldCopy"));
                verify(Quickshell.clipboardText.includes("2026년 12월 31일"));
                sampleState.clock.date = new Date(Date.UTC(2026,11,7,0,30));
                compare(child("worldHeading").text,"서울 2027-01-01 00:30 기준");
                typeInto("worldDate","2027-07-01");
                compare(child("worldTime_newyork").text,"11:30");
                typeInto("worldDate","2027-02-29");
                verify(child("worldTimeError").visible);
                verify(!child("worldCopy").enabled);
                verify(findChild(widget,"worldRow_seoul") === null);
                click(child("worldUseNow"));
                compare(child("worldDate").text,"");
                compare(child("worldTime").text,"");
                compare(child("worldHeading").text,"지금");
                compare(child("worldTime_seoul").text,"09:30");
                const base = child("worldBaseCity");
                base.forceActiveFocus(Qt.TabFocusReason);
                for (let i = 0; i < 10; i++) keyClick(Qt.Key_Down);
                compare(base.currentValue,"newyork");
                typeInto("worldDate","2027-11-07");
                typeInto("worldTime","01:30");
                const occurrence = child("worldOccurrence");
                tryVerify(() => occurrence.visible);
                compare(child("worldTime_seoul").text,"14:30");
                occurrence.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Down);
                compare(child("worldTime_seoul").text,"15:30");
                sampleState.clock.date = new Date(Date.UTC(2026,11,8,0,30));
                compare(occurrence.currentIndex,1);
                typeInto("worldDate","2027-11-08");
                verify(!occurrence.visible);
                typeInto("worldDate","2027-11-07");
                tryVerify(() => occurrence.visible);
                compare(occurrence.currentIndex,0);
            });
        }
        function test_world_clock_cities_and_base_city_by_keyboard() {
            withClock(Date.UTC(2026, 11, 6, 0, 30), () => {
                create(toolsComponent, {width: 300, height: 500});
                click(child("toolTab_world"));
                verify(findChild(widget, "worldRow_tokyo") === null);
                const tokyo = child("worldCity_tokyo");
                verify(tokyo.width >= 48 && tokyo.height >= 48);
                click(tokyo);
                tryVerify(() => findChild(widget, "worldRow_tokyo") !== null);
                verify(tokyo.Accessible.checked);
                keyClick(Qt.Key_Space);
                tryVerify(() => findChild(widget, "worldRow_tokyo") === null);
                verify(!child("worldCity_seoul").enabled, "The base city stays listed");

                const base = child("worldBaseCity");
                base.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Down);
                compare(base.currentValue, "tokyo");
                verify(child("worldCity_seoul").enabled);
                verify(!child("worldCity_tokyo").enabled);
                verify(child("worldRow_seoul").Accessible.name.indexOf("시차 없음") >= 0);
                verify(child("worldRow_london").Accessible.name.indexOf("9시간 느림") >= 0);
                compare(child("worldTime_tokyo").text, "09:30");
            });
        }
        function chooseByKeyboard(name, index) {
            const choice = child(name);
            choice.forceActiveFocus(Qt.TabFocusReason);
            for (let i = 0; i < 8 && choice.currentIndex !== index; i++)
                keyClick(choice.currentIndex < index ? Qt.Key_Down : Qt.Key_Up);
            compare(choice.currentIndex, index);
        }
        function openRandom(rng) {
            create(toolsComponent);
            click(child("toolTab_random"));
            const tool = child("randomTool");
            tool.rng = rng;
            return tool;
        }
        function test_random_draw_uses_only_the_observed_recipe() {
            let calls = 0;
            const tool = openRandom(() => { calls++; return 0; });
            const draw = child("randomDraw");
            const min = child("randomMin");
            const original = min.text;
            draw.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => fullyVisible(draw));
            mousePress(draw);
            min.text = "5";
            min.text = original;
            mouseRelease(draw);
            compare(tool.draws, 0);
            compare(calls, 0, "rejected contact does not consume random numbers");
            click(draw);
            compare(tool.draws, 1);
            verify(calls > 0);
            const prior = tool.drawIntent();
            const used = calls;
            chooseByKeyboard("randomMode", 2);
            verify(!tool.draw(prior));
            compare(tool.draws, 1);
            compare(calls, used);
            click(draw);
            compare(tool.draws, 2);
            const hidden = tool.drawIntent();
            click(child("toolTab_units"));
            click(child("toolTab_random"));
            verify(!tool.draw(hidden));
            compare(tool.draws, 2);
        }
        function test_random_numbers_draw_copy_repeats_and_errors() {
            const tool = openRandom(() => 0);
            const result = child("randomResult");
            compare(result.visible, false);
            const draw = child("randomDraw");
            verify(draw.width >= 48 && draw.height >= 48);
            click(draw);
            compare(result.visible, true);
            compare(result.value, "1");
            compare(result.detail, "1~100 · 중복 없음");
            compare(tool.announcement, "뽑기 결과 1, 1~100 · 중복 없음");
            compare(tool.draws, 1);
            // The same button draws again from the keyboard and keeps focus.
            verify(draw.activeFocus);
            keyClick(Qt.Key_Return);
            compare(tool.draws, 2);
            verify(draw.activeFocus);
            click(findChild(result, "copyResult"));
            compare(Quickshell.clipboardText, "1");

            typeInto("randomMax", "3");
            typeInto("randomCount", "5");
            click(draw);
            compare(result.valid, false);
            verify(result.error.indexOf("3개뿐") >= 0 && result.error.indexOf("중복 허용") >= 0);
            const message = findChild(result, "toolResultText");
            compare(message.Accessible.role, Accessible.AlertMessage);
            compare(tool.announcement, result.error);
            compare(findChild(result, "copyResult").visible, false);

            const repeats = child("randomAllowRepeats");
            click(repeats);
            verify(repeats.Accessible.checked);
            click(draw);
            compare(result.value, "1, 1, 1, 1, 1");
            typeInto("randomCount", "101");
            click(draw);
            verify(result.error.indexOf("최대 100개") >= 0);
            typeInto("randomMin", "x");
            click(draw);
            compare(result.error, "최솟값을 정수로 입력하세요.");
        }
        function test_random_items_pick_and_order_ignore_blank_entries() {
            const tool = openRandom(() => 0);
            chooseByKeyboard("randomMode", 1);
            compare(tool.mode, "items");
            const items = child("randomItems");
            items.text = "철수\n , 영희\n\n  \n민수";
            compare(child("randomItemCount").text, "항목 3개");
            typeInto("randomCount", "2");
            click(child("randomDraw"));
            const result = child("randomResult");
            compare(result.value, "철수, 영희");
            compare(result.detail, "3개 중 2개");
            typeInto("randomCount", "4");
            click(child("randomDraw"));
            verify(result.error.indexOf("3개뿐") >= 0);

            chooseByKeyboard("randomItemAction", 1);
            // Switching what to do clears the previous result and the count.
            compare(result.visible, false);
            compare(child("randomCount").visible, false);
            compare(child("randomDraw").text, "순서 섞기");
            click(child("randomDraw"));
            compare(result.value, "1. 영희\n2. 민수\n3. 철수");
            click(findChild(result, "copyResult"));
            compare(Quickshell.clipboardText, "1. 영희\n2. 민수\n3. 철수");
            compare(tool.announcement, "뽑기 결과 1. 영희, 2. 민수, 3. 철수, 3개 순서");

            // Tab leaves the multi-line field instead of inserting a tab.
            items.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Tab);
            verify(!items.activeFocus);
            compare(items.text, "철수\n , 영희\n\n  \n민수");
            items.text = " , ";
            click(child("randomDraw"));
            verify(result.error.indexOf("항목을") === 0);
        }
        function test_random_oversized_roster_is_never_partially_drawn() {
            let calls=0;
            openRandom(() => { calls++; return 0; });
            chooseByKeyboard("randomMode",1);
            const items=child("randomItems");
            items.text="a,b";
            child("randomCount").text="1";
            click(child("randomDraw"));
            const result=child("randomResult");
            verify(result.valid);
            const before=calls;
            items.text=Array.from({length:501},(_,i)=>"p"+i).join(",");
            tryVerify(()=>!result.visible);
            verify(child("randomItemCount").text.includes("초과"));
            for (let action=0; action<3; ++action) {
                if (action) chooseByKeyboard("randomItemAction",action);
                child("randomCount").text="2";
                click(child("randomDraw"));
                verify(!result.valid);
                verify(result.error.includes("전체 명단"));
            }
            compare(calls,before);
        }
        function test_random_groups_are_balanced_and_duplicate_policy_is_explicit() {
            openRandom(() => 0);
            chooseByKeyboard("randomMode",1);
            const items=child("randomItems");
            items.text="가,나,다,라,마,가";
            chooseByKeyboard("randomItemAction",2);
            child("randomCount").text="2";
            click(child("randomDraw"));
            const result=child("randomResult");
            verify(!result.valid);
            verify(result.error.includes("중복"));
            click(child("randomDeduplicate"));
            click(child("randomDraw"));
            verify(result.valid);
            verify(result.value.includes("1팀 (3명)"));
            verify(result.value.includes("2팀 (2명)"));
            click(findChild(result,"copyResult"));
            compare(Quickshell.clipboardText,result.value);
            const previous=Quickshell.clipboardText;
            items.text="가,나,다,라";
            tryVerify(()=>!result.visible);
            compare(Quickshell.clipboardText,previous);
            click(child("randomDraw"));
            verify(result.valid);
            child("randomCount").text="3";
            tryVerify(()=>!result.visible);
            compare(Quickshell.clipboardText,previous);
        }
        function test_random_dice_and_coins() {
            const values = [0, 0.5, 0.99999];
            let index = 0;
            const tool = openRandom(() => values[index++ % values.length]);
            chooseByKeyboard("randomMode", 2);
            compare(child("randomDraw").text, "굴리기");
            typeInto("randomCount", "3");
            click(child("randomDraw"));
            const result = child("randomResult");
            compare(result.value, "1, 4, 6");
            compare(result.detail, "6면 3개 · 합계 11");
            chooseByKeyboard("randomSides", 5);
            compare(tool.sides, 20);
            index = 2;
            typeInto("randomCount", "1");
            click(child("randomDraw"));
            compare(result.value, "20");
            chooseByKeyboard("randomChance", 1);
            compare(child("randomSides").visible, false);
            compare(child("randomDraw").text, "던지기");
            index = 0;
            typeInto("randomCount", "2");
            click(child("randomDraw"));
            compare(result.value, "앞면, 뒷면");
            compare(result.detail, "앞면 1 · 뒷면 1");
        }
        function test_random_result_motion_follows_reduced_motion() {
            sampleTheme.motionEnabled = true;
            sampleTheme.reducedMotion = false;
            sampleTheme.fades = true;
            sampleTheme.travel = 12;
            openRandom(() => 0);
            const transition = child("randomResultTransition");
            tryCompare(transition, "running", false);
            click(child("randomDraw"));
            tryVerify(() => transition.running);
            verify(transition.poseScale < 1 && transition.poseY > 0);
            tryCompare(transition, "running", false, 3000);
            compare(transition.poseScale, 1);
            compare(child("randomResult").scale, 1);
            sampleTheme.reducedMotion = true;
            click(child("randomDraw"));
            // Reduced motion keeps the card in place; at most a short fade.
            compare(child("randomResult").scale, 1);
            tryCompare(transition, "running", false, 1000);
            compare(child("randomResult").opacity, 1);
        }
    }
}
