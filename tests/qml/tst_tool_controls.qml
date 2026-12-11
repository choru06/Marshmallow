// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtTest
import "shell" as Shell

// The shared everyday-tool controls on their own: keyboard use, announced
// names, touch sizes and boundaries that every tool page relies on.
Item {
    id: root
    width: 480
    height: 720
    EverydayTheme {
        id: sampleTheme
        property bool highContrast: false
        property bool reduceTransparency: false
        property string graphicsQuality: "balanced"
        property int glossStrength: 60
        property int textureStrength: 45
    }

    Column {
        id: controls
        width: 400
        spacing: 12
        LayoutMirroring.childrenInherit: true
        Shell.ToolChoice {
            id: choice
            width: 400
            theme: sampleTheme
            label: "길이 단위"
            model: [{id: "mm", label: "밀리미터"}, {id: "cm", label: "센티미터"}, {id: "m", label: "미터"}]
        }
        Shell.ToolField {
            id: field
            width: 400
            theme: sampleTheme
            label: "값"
        }
        Shell.ToolResult {
            id: result
            width: 400
            theme: sampleTheme
        }
    }
    SignalSpy { id: activated; target: choice; signalName: "activated" }
    SignalSpy { id: copied; target: result; signalName: "copyRequested" }

    TestCase {
        name: "ToolControls"
        when: windowShown

        function init() {
            choice.popup.close();
            choice.currentIndex = 0;
            field.text = "";
            result.valid = false;
            result.value = "";
            result.detail = "";
            result.error = "";
            result.copyValue = Qt.binding(() => result.value);
            activated.clear();
            copied.clear();
            root.forceActiveFocus();
            controls.LayoutMirroring.enabled = false;
            sampleTheme.highContrast = false;
            sampleTheme.reduceTransparency = false;
            sampleTheme.graphicsQuality = "balanced";
            // Settle the Column after a preceding test restores larger type.
            controls.forceLayout();
        }
        function resultText() {
            const text = findChild(result, "toolResultText");
            verify(text !== null);
            return text;
        }
        function copyButton() {
            const button = findChild(result, "copyResult");
            verify(button !== null);
            return button;
        }

        function test_live_large_type_fits_field_and_choice_rows() {
            const original = sampleTheme.typeScale;
            try {
                const initial = field.implicitHeight;
                sampleTheme.typeScale = Object.assign({}, original, {body: 42, control: 42});
                field.text = "한글 128.5";
                tryVerify(() => field.implicitHeight > initial);
                verify(field.height >= field.contentHeight + field.topPadding + field.bottomPadding - 1);
                verify(choice.height >= choice.contentItem.implicitHeight + 2 * 8);
                choice.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(choice.popup, "opened", true);
                const list = choice.popup.contentItem;
                tryVerify(() => list.itemAtIndex(choice.currentIndex) !== null);
                const option = list.itemAtIndex(choice.currentIndex);
                const stamp = findChild(option, "toolChoiceSelectionStamp");
                verify(stamp && stamp.visible);
                verify(stamp.height > 24);
                verify(option.height >= stamp.height + 16);
                verify(option.contentItem.rightPadding >= stamp.width + 16);
                keyClick(Qt.Key_Escape);
                controls.LayoutMirroring.enabled = true;
                keyClick(Qt.Key_Space);
                tryCompare(choice.popup, "opened", true);
                tryVerify(() => choice.popup.contentItem.itemAtIndex(choice.currentIndex) !== null);
                const mirrored = choice.popup.contentItem.itemAtIndex(choice.currentIndex);
                verify(mirrored.contentItem.leftPadding >= choice.stampSize + 16);
                compare(choice.currentIndex, 0);
            } finally {
                choice.popup.close();
                controls.LayoutMirroring.enabled = false;
                sampleTheme.typeScale = original;
            }
        }
        function test_choice_is_named_and_touch_sized() {
            compare(choice.Accessible.name, "길이 단위");
            verify(choice.height >= 48, "choice height " + choice.height);
            compare(choice.displayText, "밀리미터");
            compare(choice.currentValue, "mm");
        }

        function test_choice_keyboard_moves_and_clamps_at_the_ends() {
            choice.forceActiveFocus(Qt.TabFocusReason);
            verify(choice.activeFocus);
            compare(choice.background.border.width, 2, "a focused choice shows its focus ring");
            keyClick(Qt.Key_Up);
            compare(choice.currentIndex, 0, "Up at the first option stays there");
            compare(activated.count, 0, "no change, no activation");
            keyClick(Qt.Key_Down);
            compare(choice.currentIndex, 1);
            compare(choice.currentValue, "cm");
            compare(activated.count, 1);
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Down);
            compare(choice.currentIndex, 2, "Down at the last option stays there");
            compare(choice.currentValue, "m");
            compare(activated.count, 2);
            verify(choice.activeFocus);
        }

        function test_choice_popup_opens_selects_and_returns_focus() {
            choice.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(choice.popup, "opened", true);
            const list = choice.popup.contentItem;
            tryCompare(list, "count", 3);
            const names = ["밀리미터", "센티미터", "미터"];
            for (let index = 0; index < list.count; index++) {
                tryVerify(() => list.itemAtIndex(index) !== null, 1000, "option " + index + " is created");
                const option = list.itemAtIndex(index);
                verify(option.height >= 48, "option " + index + " height " + option.height);
                compare(option.Accessible.name, names[index]);
            }
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Return);
            tryCompare(choice.popup, "visible", false);
            compare(choice.currentValue, "m");
            compare(activated.count, 1);
            verify(choice.activeFocus, "focus returns to the choice");
        }

        function test_choice_escape_keeps_the_value() {
            choice.currentIndex = 1;
            choice.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(choice.popup, "opened", true);
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Escape);
            tryCompare(choice.popup, "visible", false);
            compare(choice.currentValue, "cm");
            compare(activated.count, 0);
            verify(choice.activeFocus);
        }

        function test_choice_long_popup_reveals_selection_and_preserves_cancel() {
            // ComboBox exposes a live sequence wrapper; keep a detached copy.
            const oldModel = Array.from(choice.model);
            try {
                choice.model = Array.from({length: 30}, (_, i) => ({id: String(i), label: "항목 " + i}));
                choice.popupWidth = root.Window.window.width * 2;
                choice.currentIndex = 24;
                compare(choice.popup.implicitHeight, 280, "closed delegates do not determine the height");
                choice.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(choice.popup, "opened", true);
                const list = choice.popup.contentItem;
                verify(choice.popup.width <= root.Window.window.width - 2 * choice.popupMargin);
                compare(choice.popup.implicitHeight, 280);
                tryVerify(() => {
                    const item = list.itemAtIndex(24);
                    if (!item) return false;
                    const y = item.mapToItem(list, 0, 0).y;
                    return y >= -0.5 && y + item.height <= list.height + 0.5;
                });
                keyClick(Qt.Key_Down);
                compare(choice.currentIndex, 24, "highlight is not the committed selection");
                keyClick(Qt.Key_Escape);
                tryCompare(choice.popup, "visible", false);
                compare(choice.currentIndex, 24);
                compare(activated.count, 0);
            } finally {
                choice.popup.close();
                choice.popupWidth = Qt.binding(() => choice.width);
                choice.model = oldModel;
                choice.currentIndex = 0;
            }
        }
        function test_choice_long_value_wraps_with_a_fixed_selection_stamp() {
            const old = Array.from(choice.model);
            try {
                choice.width = 180;
                choice.model = [{id:"long",label:"연결 상태를 확인하지 못한 네트워크 장치의 설정을 다시 확인"},
                    {id:"short",label:"자동"}];
                choice.currentIndex = 0;
                tryVerify(() => choice.contentItem.lineCount > 1);
                verify(choice.height >= choice.contentItem.contentHeight + 20);
                compare(choice.Accessible.description,choice.model[0].label);
                choice.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(choice.popup,"opened",true);
                const list=choice.popup.contentItem;
                tryVerify(() => list.itemAtIndex(0) !== null);
                const row=list.itemAtIndex(0);
                const text=findChild(row,"toolChoiceOptionText");
                verify(text && text.lineCount>1);
                verify(row.height>=text.contentHeight+20);
                const mark=findChild(row,"toolChoiceSelectionStamp");
                verify(mark.visible);
                controls.LayoutMirroring.enabled=true;
                tryCompare(choice,"mirrored",true);
                verify(mark.x < row.width/2);
                keyClick(Qt.Key_Escape);
                tryCompare(choice.popup,"visible",false);
                compare(activated.count,0);
            } finally {
                choice.popup.close();
                controls.LayoutMirroring.enabled=false;
                choice.width=400;
                choice.model=old;
                choice.currentIndex=0;
            }
        }

        function test_choice_stamp_uses_a_separate_reading_band_at_narrow_width() {
            failOnWarning(/.?/);
            const original = sampleTheme.typeScale;
            try {
                sampleTheme.typeScale = Object.assign({}, original, {control: 42});
                choice.popupWidth = 72;
                choice.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(choice.popup, "opened", true);
                const list = choice.popup.contentItem;
                tryVerify(() => list.itemAtIndex(0) !== null);
                const row = list.itemAtIndex(0);
                const text = findChild(row, "toolChoiceOptionText");
                const stamp = findChild(row, "toolChoiceSelectionStamp");
                verify(text && stamp && stamp.visible);
                compare(row.sealPlan.mode, "stacked");
                verify(row.availableWidth >= Math.min(row.width, sampleTheme.typeScale.control));
                verify(choice.popup.initialSeal.bottomReserve > 0);
                verify(choice.popup.implicitHeight >= Math.min(choice.popupMaximumHeight,
                    choice.count * Math.max(choice.optionHeight, choice.implicitHeight) + 2 * choice.popup.padding));
                compare(text.leftPadding, 0);
                compare(text.rightPadding, 0);
                verify(stamp.y >= text.y + text.height + 7.99);
                verify(stamp.x >= 0 && stamp.x + stamp.width <= row.width);
                verify(stamp.y + stamp.height <= row.height);
                const h = row.height;
                controls.LayoutMirroring.enabled = true;
                tryCompare(choice, "mirrored", true);
                compare(row.height, h);
                compare(stamp.x, (row.width - stamp.width) / 2);
                keyClick(Qt.Key_Escape);
                compare(activated.count, 0);
                compare(choice.currentIndex, 0);
            } finally {
                choice.popup.close();
                choice.popupWidth = Qt.binding(() => choice.width);
                controls.LayoutMirroring.enabled = false;
                sampleTheme.typeScale = original;
            }
        }
        function test_choice_model_replacement_and_hidden_popup_cancel_prospective_selection() {
            const old=Array.from(choice.model);
            try {
                choice.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(choice.popup,"opened",true);
                keyClick(Qt.Key_Down);
                compare(choice.currentValue,"mm");
                choice.model=[{id:"new",label:"새 값"},{id:"other",label:"다른 값"}];
                tryCompare(choice.popup,"visible",false);
                compare(activated.count,0);
                choice.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(choice.popup,"opened",true);
                choice.enabled=false;
                tryCompare(choice.popup,"visible",false);
                compare(activated.count,0);
                choice.enabled=true;
                choice.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(choice.popup,"opened",true);
                choice.visible=false;
                tryCompare(choice.popup,"visible",false);
                compare(activated.count,0);
            } finally {
                choice.visible=true;
                choice.enabled=true;
                choice.popup.close();
                choice.model=old;
                choice.currentIndex=0;
            }
        }

        function test_choice_popup_stays_inside_a_short_window() {
            verify(choice.popup.implicitHeight <= Math.max(choice.implicitHeight, root.Window.window.height));
            verify(choice.popup.implicitHeight <= 280);
        }

        function test_field_is_named_and_limited() {
            compare(field.Accessible.name, "값");
            verify(field.height >= 48);
            field.forceActiveFocus(Qt.TabFocusReason);
            compare(field.background.border.width, 2);
            let text = "";
            for (let index = 0; index < 70; index++) text += "9";
            keyClick(Qt.Key_A, Qt.ControlModifier);
            for (const character of text) keyClick(character);
            compare(field.length, 64, "typing stops at the field's limit");
            field.focus = false;
            compare(field.background.border.width, 1);
        }

        function test_shared_well_obeys_semantic_focus_and_finish_policy() {
            const inputLip = findChild(field.background, "toolWellLip");
            const choiceLip = findChild(choice.background, "toolWellLip");
            verify(inputLip !== null && choiceLip !== null);
            compare(inputLip.visible, true);
            compare(choiceLip.visible, true);
            field.forceActiveFocus(Qt.TabFocusReason);
            compare(field.background.border.width, 2);
            compare(field.background.border.color, sampleTheme.berry);
            compare(inputLip.visible, false);
            root.forceActiveFocus();
            compare(inputLip.visible, true);
            sampleTheme.highContrast = true;
            compare(field.background.border.width, 2);
            compare(choice.background.border.width, 2);
            compare(inputLip.visible, false);
            compare(choiceLip.visible, false);
            sampleTheme.highContrast = false;
            sampleTheme.reduceTransparency = true;
            compare(inputLip.visible, false);
            sampleTheme.reduceTransparency = false;
            sampleTheme.graphicsQuality = "simple";
            compare(choiceLip.visible, false);
            sampleTheme.graphicsQuality = "balanced";
            field.readOnly = true;
            compare(inputLip.visible, false);
            field.readOnly = false;
        }
        function test_well_recovery_stops_at_contact_and_policy_boundaries() {
            const well = field.background;
            const lip = findChild(well, "toolWellLip");
            const oldTravel = sampleTheme.travel;
            try {
                sampleTheme.motionEnabled = true;
                sampleTheme.reducedMotion = false;
                sampleTheme.travel = 12;
                root.forceActiveFocus();
                tryCompare(well, "lipDepth", 1);
                const bounds = field.mapToItem(root, 0, 0);
                field.forceActiveFocus(Qt.TabFocusReason);
                compare(well.border.width, 2);
                compare(well.lipDepth, 0);
                compare(lip.visible, false);
                root.forceActiveFocus();
                verify(well.finishRunning);
                tryVerify(() => well.lipDepth > 0 && well.lipDepth < 1);
                field.forceActiveFocus(Qt.TabFocusReason);
                compare(well.lipDepth, 0);
                verify(!well.finishRunning);
                root.forceActiveFocus();
                verify(well.finishRunning);
                sampleTheme.highContrast = true;
                compare(well.lipDepth, 0);
                verify(!well.finishRunning);
                compare(lip.visible, false);
                sampleTheme.highContrast = false;
                compare(well.lipDepth, 1);
                verify(!well.finishRunning);
                field.forceActiveFocus(Qt.TabFocusReason);
                root.forceActiveFocus();
                verify(well.finishRunning);
                sampleTheme.reducedMotion = true;
                compare(well.lipDepth, 1);
                verify(!well.finishRunning);
                compare(field.mapToItem(root, 0, 0), bounds);
                field.visible = false;
                compare(well.lipDepth, 0);
                field.visible = true;
                compare(well.lipDepth, 1);
            } finally {
                field.visible = true;
                root.forceActiveFocus();
                sampleTheme.motionEnabled = false;
                sampleTheme.reducedMotion = true;
                sampleTheme.highContrast = false;
                sampleTheme.travel = oldTravel;
            }
        }
        function test_disclosure_and_selection_stamp_follow_committed_state_in_rtl() {
            controls.LayoutMirroring.enabled = true;
            tryCompare(choice, "mirrored", true);
            const chevron = findChild(choice, "toolChoiceChevron");
            verify(chevron !== null);
            verify(chevron.x < choice.width / 2);
            verify(choice.leftPadding > choice.rightPadding);
            choice.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(choice.popup, "opened", true);
            compare(chevron.rotation, 180);
            const list = choice.popup.contentItem;
            tryVerify(() => list.itemAtIndex(0) !== null && list.itemAtIndex(1) !== null);
            const first = findChild(list.itemAtIndex(0), "toolChoiceSelectionStamp");
            const second = findChild(list.itemAtIndex(1), "toolChoiceSelectionStamp");
            verify(first !== null && second !== null);
            compare(first.visible, true);
            compare(second.visible, false);
            keyClick(Qt.Key_Down);
            compare(first.visible, true);
            compare(second.visible, false);
            keyClick(Qt.Key_Escape);
            tryCompare(choice.popup, "visible", false);
            compare(chevron.rotation, 0);
            compare(choice.currentIndex, 0);
            compare(activated.count, 0);
        }
        function test_invalid_result_is_an_alert_without_copy() {
            result.error = "숫자를 입력해 주세요";
            const text = resultText();
            compare(text.text, "숫자를 입력해 주세요");
            compare(text.Accessible.role, Accessible.AlertMessage);
            compare(text.Accessible.name, "숫자를 입력해 주세요");
            compare(result.border.width, 1);
            sampleTheme.highContrast = true;
            compare(result.border.width, 2);
            verify(!copyButton().visible);
            verify(!copyButton().enabled);
        }

        function test_valid_result_is_announced_and_copied_once() {
            result.valid = true;
            result.value = "12.5 cm";
            const text = resultText();
            compare(text.Accessible.role, Accessible.StaticText);
            compare(text.Accessible.name, "결과 12.5 cm");
            const button = copyButton();
            verify(button.visible && button.enabled);
            verify(button.height >= 48 && button.width >= 48);
            compare(button.Accessible.name, "계산 결과 복사");
            mouseClick(button);
            compare(copied.count, 1);
            compare(copied.signalArguments[0][0], "12.5 cm");
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(copied.count, 2, "keyboard activation copies once too");
            verify(button.activeFocus);
        }

        function test_copy_value_can_differ_and_empty_disables() {
            result.valid = true;
            result.value = "1,234";
            result.copyValue = "1234";
            mouseClick(copyButton());
            compare(copied.signalArguments[0][0], "1234");
            result.copyValue = "";
            verify(copyButton().visible);
            verify(!copyButton().enabled, "nothing to copy");
            mouseClick(copyButton());
            compare(copied.count, 1);
        }

        function test_result_switches_back_to_error() {
            result.valid = true;
            result.value = "3";
            result.error = "값이 너무 큽니다";
            result.valid = false;
            compare(resultText().text, "값이 너무 큽니다");
            compare(resultText().Accessible.role, Accessible.AlertMessage);
            verify(!copyButton().visible);
        }
    }
}
