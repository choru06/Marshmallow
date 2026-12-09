// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtTest
import "shell" as Shell
import "TestPalettes.js" as Palettes

Item {
    id: root
    width: 480
    height: 640

    QtObject {
        id: theme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property bool highContrast: false
        property bool reduceTransparency: false
        property bool isDark: false
        property bool motionEnabled: false
        property real motionStrength: 1
        property real travel: 0
        property int radius: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? ms : 0; }
    }

    Column {
        width: 400
        spacing: 12
        Shell.Segmented {
            id: choices
            width: 400
            theme: theme
            label: "화면 모드"
            options: [["light", "낮"], ["dark", "밤"], ["system", "시스템"]]
            current: "light"
            onChosen: value => current = value
        }
        Shell.ListRow {
            id: toggleRow
            objectName: "motion"
            width: 400
            theme: theme
            toggle: true
            text: "움직임 줄이기"
            onClicked: current = !current
        }
        Shell.LevelBar {
            id: level
            width: 400
            theme: theme
            label: "음량"
            symbol: "speaker"
            level: 20
        }
        Shell.TouchButton {
            id: strongButton
            theme: theme
            strong: true
            hoverEnabled: true
            text: "두 창 나란히"
        }
        RowLayout {
            width: 200
            Shell.TouchButton {
                id: compactButton
                theme: theme
                Layout.preferredWidth: 44
                baseHeight: 44
                symbol: "go-previous"
                label: "이전 달"
            }
            Item { Layout.fillWidth: true }
        }
        // The control center's single power mode control, last in the Tab order.
        Shell.Segmented {
            id: powerChoices
            width: 400
            theme: theme
            label: "전원 모드"
            options: [["power-saver", "절전"], ["balanced", "균형"], ["performance", "성능"]]
            current: "balanced"
            onChosen: value => current = value
        }
    }

    // A component's own required "theme" would shadow the fixture id, so tests pass it in.
    Component { id: headingLabel; Shell.ToolLabel { heading: true; text: "클립보드 기록" } }
    Component { id: plainLabel; Shell.ToolLabel { text: "설명" } }
    Component { id: unitPanel; Shell.UnitTool {} }
    Component { id: motionPreview; Shell.MotionGesturePreview {} }
    Component {
        id: reasonButton
        Shell.TouchButton { text: "고정"; disabledReason: "고정은 5개까지 할 수 있습니다." }
    }
    Component {
        id: spareLevel
        Shell.LevelBar { width: 400; label: "밝기"; symbol: "brightness"; level: 40 }
    }
    SignalSpy { id: settledSpy; signalName: "settled" }

    TestCase {
        name: "ShellAccessibility"
        when: windowShown

        function test_shell_panels_compile() {
            compare(unitPanel.status, Component.Ready);
            compare(motionPreview.status, Component.Ready);
        }

        function init() {
            theme.highContrast = false;
            theme.reduceTransparency = false;
            theme.motionEnabled = false;
            theme.travel = 0;
            setPalette(Palettes.light.Strawberry, false);
            choices.current = "light";
            powerChoices.current = "balanced";
            toggleRow.current = false;
            toggleRow.enabled = true;
            strongButton.enabled = true;
            strongButton.animateAvailability = true;
            level.level = 20;
            root.forceActiveFocus(Qt.OtherFocusReason);
            mouseMove(root, root.width - 2, root.height - 2);
        }

        function setPalette(palette, dark) {
            theme.isDark = dark;
            theme.paper = palette.view;
            theme.card = palette.card;
            theme.tint = palette.tint;
            theme.berry = palette.accent;
            theme.ink = palette.ink;
            theme.secondary = palette.muted;
            theme.hover = Qt.tint(theme.paper, Qt.rgba(theme.berry.r, theme.berry.g, theme.berry.b, 0.08));
            theme.pressed = Qt.tint(theme.tint, Qt.rgba(theme.berry.r, theme.berry.g, theme.berry.b, 0.15));
        }

        function luminance(color) {
            function linear(channel) {
                return channel <= 0.04045 ? channel / 12.92 : Math.pow((channel + 0.055) / 1.055, 2.4);
            }
            return 0.2126 * linear(color.r) + 0.7152 * linear(color.g) + 0.0722 * linear(color.b);
        }

        function verifyLabelContrast() {
            const foreground = luminance(strongButton.background.foreground);
            const background = luminance(strongButton.background.color);
            const ratio = (Math.max(foreground, background) + 0.05) / (Math.min(foreground, background) + 0.05);
            verify(ratio >= 4.5, "emphasized action label contrast: " + ratio);
        }

        function test_strong_action_remains_readable_with_pointer_and_keyboard_data() {
            const cases = [];
            for (const name of Object.keys(Palettes.light)) {
                cases.push({tag: name, palette: Palettes.light[name], dark: false});
                cases.push({tag: name + "Dark", palette: Palettes.dark[name], dark: true});
            }
            return cases;
        }

        function test_strong_action_remains_readable_with_pointer_and_keyboard(data) {
            setPalette(data.palette, data.dark);
            verifyLabelContrast();
            mouseMove(strongButton, strongButton.width / 2, strongButton.height / 2);
            tryCompare(strongButton, "hovered", true);
            verifyLabelContrast();
            mousePress(strongButton);
            verifyLabelContrast();
            mouseRelease(strongButton);
            root.forceActiveFocus(Qt.OtherFocusReason);
            strongButton.forceActiveFocus(Qt.TabFocusReason);
            tryCompare(strongButton, "visualFocus", true);
            verifyLabelContrast();
            // Check the painted focus outline, not merely an internal focus flag.
            const image = grabImage(strongButton);
            fuzzyCompare(image.pixel(Math.floor(strongButton.width / 2), 4), theme.paper, 0.02);
        }

        function test_keyboard_focus_ring_tracks_high_contrast() {
            strongButton.forceActiveFocus(Qt.TabFocusReason);
            const ring = findChild(strongButton, "pressFocusRing");
            verify(ring.visible);
            compare(ring.border.width, 2);
            theme.highContrast = true;
            compare(ring.border.width, 3);
            compare(strongButton.background.border.width, 2);
        }

        function test_compact_buttons_keep_a_48_pixel_touch_target() {
            verify(compactButton.width >= 48, "layout cannot shrink the touch width");
            verify(compactButton.height >= 48, "compact styling cannot shrink the touch height");
        }

        function test_radio_group_arrows_home_end_and_tab() {
            mouseClick(choices, choices.width / 6, choices.height / 2);
            keyClick(Qt.Key_Right);
            compare(choices.current, "dark");
            keyClick(Qt.Key_End);
            compare(choices.current, "system");
            keyClick(Qt.Key_Right);
            compare(choices.current, "light", "arrows wrap within the group");
            keyClick(Qt.Key_Left);
            compare(choices.current, "system");
            keyClick(Qt.Key_Home);
            compare(choices.current, "light");
            keyClick(Qt.Key_Tab);
            tryCompare(toggleRow, "activeFocus", true, 1000);
            keyClick(Qt.Key_Space);
            compare(toggleRow.current, true, "Tab leaves the group in one step");
        }

        function test_segment_choice_rejects_retired_model_and_presentation() {
            failOnWarning(/.?/);
            const original = choices.options;
            choices.current = "light";
            const middle = findChild(choices, "segmentOption_1");
            verify(middle);
            const intent = choices.captureChoice(middle);
            verify(intent !== null);
            choices.options = [["light", "낮"], ["new", "새 항목"], ["system", "시스템"]];
            verify(!choices.acceptChoice(findChild(choices, "segmentOption_1"), intent));
            compare(choices.current, "light");
            choices.options = original;
            const fresh = findChild(choices, "segmentOption_1");
            const observed = choices.captureChoice(fresh);
            verify(observed !== null);
            choices.visible = false;
            choices.visible = true;
            verify(!choices.acceptChoice(fresh, observed));
            compare(choices.current, "light");
            verify(choices.acceptChoice(fresh, choices.captureChoice(fresh)));
            compare(choices.current, "dark");
            choices.current = "light";
        }

        function test_selection_mark_tracks_actual_choice_without_waiting_for_the_pill() {
            const first = findChild(choices, "segmentSelectionMark_0");
            const middle = findChild(choices, "segmentSelectionMark_1");
            const last = findChild(choices, "segmentSelectionMark_2");
            const indicator = findChild(choices, "segmentedIndicator");
            verify(first && middle && last && indicator);
            verify(first.visible && !middle.visible && !last.visible);
            theme.motionEnabled = true;
            theme.travel = 12;
            choices.current = "system";
            verify(!first.visible && !middle.visible && last.visible);
            // An outline in the non-translucent preference is not a new input target.
            theme.reduceTransparency = true;
            compare(indicator.border.width, 1);
            theme.highContrast = true;
            compare(indicator.border.width, 2);
            compare(choices.chosenIndex, 2);
            choices.current = "not-an-option";
            verify(!first.visible && !middle.visible && !last.visible && !indicator.visible);
            choices.current = "light";
            verify(first.visible);
        }
        function test_power_mode_is_one_checked_radio_group() {
            const options = [];
            const walk = item => {
                if (item.Accessible && item.Accessible.role === Accessible.RadioButton) options.push(item);
                for (const child of item.children) walk(child);
            };
            walk(powerChoices);
            compare(options.map(option => option.Accessible.name), ["절전", "균형", "성능"]);
            compare(options.map(option => option.Accessible.checked), [false, true, false]);
            compare(powerChoices.Accessible.name, "전원 모드");
            compare(options.filter(option => option.focusPolicy === Qt.StrongFocus).length, 1, "one tab stop");
            options[1].forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Left);
            compare(powerChoices.current, "power-saver");
            compare(options.map(option => option.Accessible.checked), [true, false, false]);
            for (const option of options) verify(option.height >= 48, option.Accessible.name + " touch target");
        }

        function test_disabled_toggle_cannot_be_activated_by_assistive_action() {
            toggleRow.enabled = false;
            toggleRow.Accessible.toggleAction();
            compare(toggleRow.current, false);
            toggleRow.enabled = true;
            toggleRow.Accessible.toggleAction();
            compare(toggleRow.current, true);
        }

        function test_external_selection_moves_focus_and_keeps_one_tab_stop() {
            failOnWarning(/.?/);
            choices.chooseIndex(2);
            compare(root.Window.activeFocusItem.Accessible.name, "시스템");
            choices.current = "light";
            tryVerify(() => root.Window.activeFocusItem.Accessible.name === "낮",
                      1000, "external change transfers focus after the binding settles");
            keyClick(Qt.Key_Tab);
            tryCompare(toggleRow, "activeFocus", true);
        }

        function test_reduced_motion_updates_positions_without_interpolation() {
            theme.motionEnabled = true;
            theme.travel = 0;
            const knob = findChild(toggleRow, "motionKnob");
            verify(knob !== null);
            toggleRow.current = true;
            compare(knob.x, 24, "toggle jumps directly to the new state");
            level.level = 80;
            const grip = findChild(level, "grip");
            verify(grip !== null);
            compare(grip.x, 307, "level reaches its new position without sliding");
            level.held = true;
            compare(grip.height, 26, "grip size updates without a positional animation");
            level.held = false;
        }

        function test_level_supports_keyboard_and_spoken_value() {
            level.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(level.value, 25);
            compare(level.Accessible.name, "음량");
            compare(level.Accessible.description, "25%");
            keyClick(Qt.Key_Left);
            compare(level.value, 20);
        }

        function test_tool_label_heading_is_announced_as_heading() {
            const heading = createTemporaryObject(headingLabel, root, {theme: theme});
            compare(heading.Accessible.role, Accessible.Heading);
            compare(heading.Accessible.name, "클립보드 기록");
            const body = createTemporaryObject(plainLabel, root, {theme: theme});
            compare(body.Accessible.role, Accessible.StaticText);
            compare(body.Accessible.name, "설명");
        }

        function test_high_contrast_disabled_action_remains_readable_and_settles() {
            theme.motionEnabled = true;
            theme.travel = 12;
            strongButton.enabled = false;
            tryCompare(strongButton,"opacity",0.48);
            theme.highContrast = true;
            compare(strongButton.opacity,1);
            compare(strongButton.background.strong,false);
            compare(strongButton.background.border.width,1);
            for (const dark of [false,true]) {
                const palettes=dark?Palettes.dark:Palettes.light;
                for(const name of Object.keys(palettes)) {
                    setPalette(palettes[name],dark);
                    tryCompare(strongButton.background,"color",theme.card);
                    verifyLabelContrast();
                }
            }
            strongButton.enabled=true;
            compare(strongButton.opacity,1);
            compare(strongButton.background.strong,true);
            compare(strongButton.background.border.width,2);
            theme.highContrast=false;
            strongButton.enabled=false;
            tryVerify(()=>strongButton.availabilityAmount<0.99);
            theme.highContrast=true;
            compare(strongButton.opacity,1);
            wait(300);
            compare(strongButton.availabilityAmount,1);
            compare(strongButton.opacity,1);
            theme.highContrast=false;
            tryCompare(strongButton,"opacity",0.48);
            strongButton.animateAvailability=false;
            strongButton.enabled=true;
            compare(strongButton.opacity,1);
        }
        function test_disabled_button_says_why() {
            const button = createTemporaryObject(reasonButton, root, {theme: theme});
            compare(button.Accessible.description, "", "an available action needs no reason");
            button.enabled = false;
            compare(button.Accessible.description, "고정은 5개까지 할 수 있습니다.");
            button.enabled = true;
            compare(button.Accessible.description, "");
        }

        function test_level_assistive_adjustment_reaches_the_device() {
            const bar = createTemporaryObject(spareLevel, root, {theme: theme, y: 560});
            settledSpy.target = bar;
            settledSpy.clear();
            compare(bar.Accessible.role, Accessible.Slider);
            bar.Accessible.increaseAction();
            compare(bar.value, 45);
            compare(settledSpy.count, 1);
            compare(settledSpy.signalArguments[0][0], 45);
            bar.Accessible.decreaseAction();
            compare(bar.value, 40);
            compare(settledSpy.signalArguments[1][0], 40);
        }

        function test_level_page_keys_take_larger_steps() {
            const bar = createTemporaryObject(spareLevel, root, {theme: theme, y: 560});
            settledSpy.target = bar;
            settledSpy.clear();
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_PageUp);
            compare(bar.value, 50);
            keyClick(Qt.Key_PageDown);
            keyClick(Qt.Key_PageDown);
            compare(bar.value, 30);
            compare(settledSpy.count, 3);
            bar.value = 95;
            keyClick(Qt.Key_PageUp);
            compare(bar.value, 100, "page steps stop at the end");
        }

        function test_level_ignores_an_unknown_reading() {
            const bar = createTemporaryObject(spareLevel, root, {theme: theme, y: 560});
            compare(bar.value, 40);
            bar.level = NaN;
            compare(bar.value, 40, "a missing reading never jumps the bar to an end");
            compare(bar.Accessible.description, "40%");
            bar.level = 70;
            compare(bar.value, 70);
        }
    }
}
