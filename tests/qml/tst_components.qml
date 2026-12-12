// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 480
    height: 640
    KoreanWrapFixture { id: koreanWrap }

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
        property bool isDark: false
        property bool motionEnabled: false
        property bool reducedMotion: false
        property bool fades: false
        property real motionStrength: 1
        property real travel: 0
        property int radius: 16
        property string fontFamily: "sans"
        property color pressedStrong: "#5f2434"
        property color stroke: "#d9b8be"
        property bool highContrast: false
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return 0; }
    }
    QtObject {
        id: countdown
        property bool running: false
        property bool finished: false
        property bool focus: false
        property int remaining: 0
        function add(minutes) { remaining += minutes * 60; }
        function cancel() { running = false; remaining = 0; }
    }

    Column {
        spacing: 12
        width: 400
        Shell.Segmented {
            id: segmented
            theme: theme
            width: 400
            options: [["a", "하나"], ["b", "둘"], ["c", "셋"]]
            current: "a"
            onChosen: value => current = value
        }
        Shell.ListRow { id: toggleRow; theme: theme; width: 400; toggle: true; text: "스위치"; onClicked: current = !current }
        Shell.AdjustRow {
            id: adjust
            theme: theme
            width: 400
            title: "속도"
            keyName: "speed"
            value: 1
            minimum: 0.5
            maximum: 2
            increment: 0.25
            onSettled: amount => value = amount
        }
        // A setting whose write is refused (read-only settings file): value never changes.
        Shell.AdjustRow {
            id: refused
            theme: theme
            width: 400
            title: "둥글기"
            keyName: "refused"
            value: 16
            minimum: 8
            maximum: 40
            increment: 1
        }
        Shell.LevelBar { id: bar; theme: theme; width: 400; label: "음량"; symbol: "speaker"; level: 20 }
        Shell.TouchButton { id: button; theme: theme; text: "누르기" }
        Shell.Mascot { id: mascot; theme: theme }
        Shell.Island { id: island; theme: theme; timer: countdown }
    }
    Component { id: paletteFactory; Shell.PalettePicker { width: 400 } }
    Component { id: faceFactory; Shell.PressSurface { width: 96; height: 48 } }
    Component { id: buttonFactory; Shell.TouchButton { width: 160; height: 48; text: "보관함" } }
    SignalSpy { id: chosen; target: segmented; signalName: "chosen" }
    SignalSpy { id: settled; target: adjust; signalName: "settled" }
    SignalSpy { id: level; target: bar; signalName: "settled" }
    SignalSpy { id: pressed; target: button; signalName: "clicked" }

    TestCase {
        name: "ShellComponents"
        when: windowShown

        function test_segmented_picks_the_tapped_choice() {
            chosen.clear();
            mouseClick(segmented, segmented.width * 5 / 6, segmented.height / 2);
            compare(chosen.count, 1);
            compare(segmented.current, "c");
            compare(segmented.chosenIndex, 2);
            // Tapping the choice that is already selected reports nothing.
            mouseClick(segmented, segmented.width * 5 / 6, segmented.height / 2);
            compare(chosen.count, 1);
        }

        function test_segment_contact_blocks_keyboard_and_accessibility_peer() {
            segmented.current="c";
            chosen.clear();
            const first=findChild(segmented,"segmentOption_0");
            const second=findChild(segmented,"segmentOption_1");
            mousePress(first,first.width/2,first.height/2);
            verify(first.choiceArmed);
            first.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(chosen.count,0);
            verify(first.choiceArmed);
            verify(first.activeFocus);
            verify(!segmented.acceptChoice(second,segmented.captureChoice(second)));
            mouseRelease(first,first.width/2,first.height/2);
            compare(chosen.count,1);
            compare(segmented.current,"a");
            keyClick(Qt.Key_Right);
            compare(segmented.current,"b");
            compare(chosen.count,2);
            segmented.current="a";
        }
        function test_segment_terminal_clear_cannot_dispatch_peer() {
            segmented.current="c";
            chosen.clear();
            const first=findChild(segmented,"segmentOption_0");
            mousePress(first,first.width/2,first.height/2);
            verify(first.choiceArmed);
            let changed=false;
            const redirect=()=>{
                if(changed||first.choiceArmed)return;
                changed=true;
                segmented.chooseIndex(1);
            };
            first.choiceArmedChanged.connect(redirect);
            try { mouseRelease(first,first.width/2,first.height/2); }
            finally { first.choiceArmedChanged.disconnect(redirect); }
            verify(changed);
            compare(chosen.count,1);
            compare(segmented.current,"a");
        }
        function test_toggle_row_switches() {
            compare(toggleRow.current, false);
            mouseClick(toggleRow);
            compare(toggleRow.current, true);
            verify(toggleRow.implicitHeight >= 48, "touch target");
        }

        function test_adjust_row_steps_within_its_range() {
            settled.clear();
            const slider = findChild(adjust, "speedSlider");
            verify(slider !== null);
            mouseClick(slider, slider.width - 2, slider.height / 2);
            tryVerify(() => settled.count >= 1);
            compare(adjust.value, 2);
            mouseClick(slider, 2, slider.height / 2);
            tryCompare(adjust, "value", 0.5);
        }

        function test_stacked_adjust_row_keeps_its_title_off_the_edge() {
            // Narrow rows put the title above the slider. The title must not
            // touch the top of the card or the hairline of the row above.
            adjust.width = 300;
            wait(20);
            verify(adjust.stacked);
            const title = findChild(adjust, "speedTitle");
            const slider = findChild(adjust, "speedSlider");
            verify(title.mapToItem(adjust, 0, 0).y >= 8, "title top " + title.mapToItem(adjust, 0, 0).y);
            verify(slider.mapToItem(adjust, 0, slider.height).y <= adjust.height + 0.5, "slider stays in the row");
            verify(slider.height >= 48);
            adjust.width = 400;
            wait(20);
            verify(!adjust.stacked);
        }
        function test_adjust_row_programmatic_updates_are_not_user_writes() {
            settled.clear();
            const slider = findChild(adjust, "speedSlider");
            adjust.value = 1.25;
            compare(slider.value, 1.25);
            adjust.enabled = false;
            adjust.value = 1.75;
            compare(slider.value, 1.75);
            adjust.enabled = true;
            wait(0);
            compare(settled.count, 0);
        }

        function test_adjust_row_hidden_mid_press_never_commits() {
            adjust.visible = true;
            adjust.enabled = true;
            adjust.value = 1;
            settled.clear();
            const slider = findChild(adjust, "speedSlider");
            mousePress(slider, slider.width - 2, slider.height / 2);
            adjust.visible = false;
            mouseRelease(slider, slider.width - 2, slider.height / 2);
            wait(30);
            compare(settled.count, 0);
            adjust.visible = true;
            tryCompare(slider, "value", 1);
        }

        function test_adjust_row_cancelled_contact_restores_preview_after_release() {
            adjust.visible = true;
            adjust.enabled = true;
            adjust.value = 1;
            settled.clear();
            const slider = findChild(adjust, "speedSlider");
            mousePress(slider, slider.width - 2, slider.height / 2);
            tryVerify(() => slider.pressed && slider.value !== adjust.value);
            slider.cancelPointer();
            wait(20); // any first queued reconcile runs while still pressed
            verify(slider.pointerInvalidated);
            mouseMove(slider, slider.width / 2, slider.height / 2);
            mouseRelease(slider, slider.width / 2, slider.height / 2);
            tryCompare(slider, "value", 1);
            compare(settled.count, 0);
            verify(!slider.pointerInvalidated);
            mouseClick(slider, slider.width - 2, slider.height / 2);
            tryCompare(adjust, "value", 2);
            compare(settled.count, 1);
            adjust.value = 1;
        }
        function test_adjust_row_foam_rail_preserves_geometry_and_reduced_motion() {
            const old = theme.motionEnabled;
            const reduced = theme.reducedMotion;
            const travel = theme.travel;
            const slider = findChild(adjust, "speedSlider");
            const rail = findChild(adjust, "speedRail");
            const handle = slider.handle;
            try {
                theme.motionEnabled = true;
                theme.reducedMotion = false;
                theme.travel = 12;
                adjust.value = 1;
                const x = rail.x, w = rail.width, handleWidth = handle.width;
                compare(handle.animateFeedback, true, "spatial feedback enabled");
                mousePress(slider, slider.width / 2, slider.height / 2);
                compare(handle.contacted, true, "contact armed");
                tryVerify(() => rail.height > 6.01);
                verify(rail.height <= 8);
                compare(rail.x, x);
                compare(rail.width, w);
                compare(handle.width, handleWidth);
                theme.reducedMotion = true;
                compare(rail.height, 6);
                compare(handle.scaleX, 1);
                mouseRelease(slider, slider.width / 2, slider.height / 2);
            } finally {
                theme.motionEnabled = old;
                theme.reducedMotion = reduced;
                theme.travel = travel;
                adjust.value = 1;
            }
        }
        function test_adjust_row_returns_to_the_value_in_effect_after_a_refused_change() {
            const slider = findChild(refused, "refusedSlider");
            mouseClick(slider, slider.width - 2, slider.height / 2);
            tryCompare(slider, "value", 16, 1000, "the thumb does not claim a value that was not saved");
            slider.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            tryCompare(slider, "value", 16, 1000);
        }

        function test_adjust_row_keys_take_large_steps_and_jump_to_the_ends() {
            adjust.visible = true;
            adjust.enabled = true;
            adjust.value = 1;
            const slider = findChild(adjust, "speedSlider");
            slider.forceActiveFocus(Qt.TabFocusReason);
            // 0.5–2 by 0.25 is six steps; a large step is two of them.
            compare(adjust.largeStep, 0.5);
            keyClick(Qt.Key_Right, Qt.ShiftModifier);
            tryCompare(adjust, "value", 1.5);
            keyClick(Qt.Key_PageDown);
            tryCompare(adjust, "value", 1);
            keyClick(Qt.Key_End);
            tryCompare(adjust, "value", 2);
            keyClick(Qt.Key_Right, Qt.ShiftModifier);
            compare(slider.value, 2, "clamped at the top");
            keyClick(Qt.Key_Home);
            tryCompare(adjust, "value", 0.5);
            keyClick(Qt.Key_Left);
            compare(slider.value, 0.5, "a plain arrow still belongs to the slider");
            keyClick(Qt.Key_Right);
            tryCompare(adjust, "value", 0.75);
            adjust.value = 1;
        }
        function test_adjust_row_tells_its_value_and_range() {
            adjust.value = 1.25;
            const slider = findChild(adjust, "speedSlider");
            compare(slider.Accessible.name, "속도");
            compare(slider.Accessible.description, "1.25, 0.5부터 2까지");
            adjust.value = 1;
        }
        function test_stacked_adjust_row_wraps_a_long_title() {
            tryVerify(() => koreanWrap.ready, 5000, "bundled Korean font must load");
            const oldFont = theme.fontFamily;
            try {
                theme.fontFamily = koreanWrap.family;
                adjust.width = 300;
                const title = findChild(adjust, "speedTitle");
                tryVerify(() => adjust.stacked && title.width > 0 && title.font.family === koreanWrap.family);
                wait(20);
                adjust.title = koreanWrap.twoLineSample(title.font, title.width);
                tryCompare(title, "lineCount", 2);
                verify(koreanWrap.advance(title.font, title.text) > title.width, "fixture requires wrapping");
                verify(!title.truncated, "wrapped, not cut off");
                const slider = findChild(adjust, "speedSlider");
                verify(slider.mapToItem(adjust, 0, 0).y >= title.mapToItem(adjust, 0, title.height).y - 0.5, "the slider stays below the title");
                compare(slider.Accessible.name, adjust.title);
                verify(slider.height >= 48);
            } finally {
                adjust.title = "속도";
                adjust.width = 400;
                theme.fontFamily = oldFont;
                wait(20);
            }
        }
        function test_palette_suggestions_move_with_arrows_and_show_a_check() {
            const picker = createTemporaryObject(paletteFactory, root, {theme: theme});
            picker.suggestions = [{accent: "#934358", tint: "#f5d1d8"}, {accent: "#2f6b5a", tint: "#cfeee3"},
                {accent: "#5a4a8a", tint: "#e3dcf5"}];
            wait(0);
            const first = findChild(picker, "paletteSuggestion0");
            const second = findChild(picker, "paletteSuggestion1");
            compare(first.Accessible.role, Accessible.RadioButton);
            compare(first.Accessible.checked, true);
            verify(first.text.indexOf("✓") === 0, "selection is not told by colour alone");
            verify(second.text.indexOf("✓") < 0);
            verify(first.Accessible.name.indexOf("강조색 #934358") >= 0);
            first.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(picker.selectedIndex, 1);
            verify(second.activeFocus, "focus follows the choice");
            verify(second.text.indexOf("✓") === 0);
            keyClick(Qt.Key_Down);
            compare(picker.selectedIndex, 2);
            keyClick(Qt.Key_Right);
            compare(picker.selectedIndex, 2, "stops at the last");
            keyClick(Qt.Key_Left);
            keyClick(Qt.Key_Up);
            compare(picker.selectedIndex, 0);
            compare(findChild(picker, "paletteAccentSwatch").Accessible.name, "강조색 #934358");
            compare(findChild(picker, "paletteTintSwatch").Accessible.name, "바탕색 #f5d1d8");
            verify(first.height >= 48 && first.width >= 48);
            picker.destroy();
            wait(0);
        }

        function touchTap(item, x, y) {
            const finger = touchEvent(item);
            finger.press(0, item, x, y).commit();
            finger.release(0, item, x, y).commit();
            wait(0);
        }
        function touchDrag(item, x, y, dx) {
            const finger = touchEvent(item);
            finger.press(0, item, x, y).commit();
            for (let step = 1; step <= 6; ++step) {
                finger.move(0, item, x + dx * step / 6, y).commit();
                wait(10);
            }
            finger.release(0, item, x + dx, y).commit();
            wait(0);
        }
        function test_level_bar_moves_by_drag_distance_under_a_finger() {
            bar.level = 20;
            level.clear();
            touchTap(bar, 8, 24);
            compare(Math.round(bar.value), 20, "a tap does not move the level");
            touchTap(bar, 390, 24);
            compare(Math.round(bar.value), 20, "not even at the far end");
            compare(level.count, 0);
            touchDrag(bar, 80, 24, 200);
            compare(Math.round(bar.value), 70, "the level moves by the distance dragged");
            compare(level.signalArguments[level.count - 1][0], 70);
            bar.level = 40;
            compare(Math.round(bar.value), 40, "follows the reported level again after the drag");
            // The grip never sits on the label: it hides at a very low level.
            const grip = findChild(bar, "grip");
            verify(grip !== null);
            tryCompare(grip, "visible", true);
            bar.level = 1;
            tryCompare(grip, "visible", false);
            bar.level = 40;
            verify(bar.height >= 48, "touch target");
        }
        function test_level_bar_mouse_click_sets_the_level_pointed_at() {
            bar.level = 20;
            level.clear();
            mouseClick(bar, 300, 24);
            compare(Math.round(bar.value), 75);
            compare(level.count, 1, "one write for one click");
            compare(level.signalArguments[0][0], 75);
            compare(bar.held, false);
            const writes = level.count;
            mouseClick(bar, 8, 24);
            compare(Math.round(bar.value), 75, "a click on the icon or name is not on the track");
            compare(level.count, writes);
            // Pressing and dragging continues from the clicked point.
            mousePress(bar, 200, 24);
            mouseMove(bar, 260, 24);
            mouseMove(bar, 300, 24);
            mouseRelease(bar, 300, 24);
            compare(Math.round(bar.value), 75);
            compare(level.signalArguments[level.count - 1][0], 75);
            mousePress(bar, 200, 24);
            mouseMove(bar, 150, 24);
            mouseMove(bar, 120, 24);
            mouseRelease(bar, 120, 24);
            compare(Math.round(bar.value), 30);
            compare(level.signalArguments[level.count - 1][0], 30);
            // Out at the end of the track, the click reaches 100%.
            mouseClick(bar, 399, 24);
            compare(Math.round(bar.value), 100);
            bar.level = 50;
        }
        function test_level_bar_wheel_and_keys_step_and_clamp() {
            bar.level = 50;
            level.clear();
            mouseWheel(bar, 200, 24, 0, 120);
            compare(Math.round(bar.value), 55);
            compare(level.signalArguments[level.count - 1][0], 55);
            mouseWheel(bar, 200, 24, 0, -240);
            compare(Math.round(bar.value), 45);
            // Fractions of a notch (a trackpad) add up before moving.
            const writes = level.count;
            mouseWheel(bar, 200, 24, 0, 40);
            mouseWheel(bar, 200, 24, 0, 40);
            compare(Math.round(bar.value), 45);
            compare(level.count, writes, "a gentle scroll writes nothing");
            mouseWheel(bar, 200, 24, 0, 40);
            compare(Math.round(bar.value), 50);
            bar.level = 98;
            mouseWheel(bar, 200, 24, 0, 360);
            compare(Math.round(bar.value), 100, "clamped at the top");
            bar.level = 3;
            mouseWheel(bar, 200, 24, 0, -360);
            compare(Math.round(bar.value), 0, "clamped at the bottom");
            bar.level = 40;
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(Math.round(bar.value), 45);
            keyClick(Qt.Key_Left);
            compare(Math.round(bar.value), 40);
            keyClick(Qt.Key_End);
            compare(Math.round(bar.value), 100);
            compare(level.signalArguments[level.count - 1][0], 100);
            keyClick(Qt.Key_Home);
            compare(Math.round(bar.value), 0);
            compare(level.signalArguments[level.count - 1][0], 0);
            bar.level = 40;
        }

        function test_button_creates_glyph_only_for_a_symbol() {
            const sample = createTemporaryObject(buttonFactory, root, {theme: theme});
            verify(!!sample);
            compare(findChild(sample, "shellGlyphImage"), null);
            const labelWidth = sample.implicitWidth;
            sample.symbol = "home";
            const image = findChild(sample, "shellGlyphImage");
            verify(!!image);
            tryCompare(image, "status", Image.Ready);
            tryCompare(sample, "implicitWidth", labelWidth + sample.iconSize + 8);
            sample.iconSize = 28;
            tryCompare(image, "width", 28);
            sample.symbol = "";
            tryCompare(sample, "implicitWidth", labelWidth);
            tryVerify(() => !findChild(sample, "shellGlyphImage"));
        }

        function test_button_and_face_share_concentric_default_curve() {
            const face = createTemporaryObject(faceFactory, root, {theme: theme});
            const sample = createTemporaryObject(buttonFactory, root, {theme: theme});
            verify(!!face && !!sample);
            try {
                for (const [outer, expected] of [[10, 8], [14, 10], [24, 12]]) {
                    theme.radius = outer;
                    compare(face.radius, expected);
                    compare(sample.background.radius, expected);
                }
                sample.circular = true;
                compare(sample.background.radius, 24);
                sample.curve = 17;
                compare(sample.background.radius, 17);
            } finally {
                theme.radius = 16;
            }
        }

        function test_button_reports_clicks_only_when_enabled() {
            pressed.clear();
            mouseClick(button);
            compare(pressed.count, 1);
            button.enabled = false;
            mouseClick(button);
            compare(pressed.count, 1);
            button.enabled = true;
            verify(button.height >= 48 && button.width >= 48, "touch target");
        }

        function test_button_keeps_pressed_feedback_when_dragged_outside() {
            const surface = button.background;
            const pull = findChild(button, "pressPointerPull");
            verify(pull !== null);
            mousePress(button, button.width / 2, button.height / 2);
            verify(surface.pressed);
            compare(button.z, 20);
            mouseMove(button, button.width + 20, button.height / 2);
            verify(surface.visualPressed, "pressed feedback remains while the pointer is held outside");
            compare(button.z, 20);
            mouseRelease(button, button.width + 20, button.height / 2);
            tryCompare(button, "z", 0);
            verify(!surface.pressed);
        }

        function test_button_text_follows_the_theme_type_scale() {
            const label = findLabel(button.contentItem, "누르기");
            verify(label !== null);
            compare(label.font.pixelSize, 15);
            theme.typeScale = {caption: 20, control: 23, body: 24};
            compare(label.font.pixelSize, 23);
            theme.typeScale = {caption: 13, control: 15, body: 16};
        }
        function findLabel(item, text) {
            if (item.text === text && item.font !== undefined) return item;
            for (const child of item.children) {
                const found = findLabel(child, text);
                if (found) return found;
            }
            return null;
        }

        function test_holding_the_chosen_segment_uses_the_strong_pressed_color() {
            segmented.current = "a";
            const first = findChild(segmented, "segmentFace");
            mousePress(segmented, segmented.width / 6, segmented.height / 2);
            tryVerify(() => Qt.colorEqual(first.color, theme.pressedStrong));
            mouseRelease(segmented, segmented.width / 6, segmented.height / 2);
            // An unchosen segment only takes the quiet pressed tone.
            mousePress(segmented, segmented.width / 2, segmented.height / 2);
            verify(!Qt.colorEqual(theme.pressed, theme.pressedStrong));
            tryVerify(() => segmentedFaces(segmented).some(face => Qt.colorEqual(face.color, theme.pressed)));
            mouseRelease(segmented, segmented.width / 2, segmented.height / 2);
            segmented.current = "a";
        }
        function segmentedFaces(item) {
            let result = item.objectName === "segmentFace" ? [item] : [];
            for (const child of item.children) result = result.concat(segmentedFaces(child));
            return result;
        }

        function test_list_row_focus_ring_thickens_in_high_contrast() {
            const ring = findChild(toggleRow, "listRowFocusRing");
            verify(ring !== null);
            toggleRow.forceActiveFocus(Qt.TabFocusReason);
            compare(ring.visible, true);
            compare(ring.border.width, 2);
            theme.highContrast = true;
            compare(ring.border.width, 3);
            theme.highContrast = false;
            button.forceActiveFocus(Qt.TabFocusReason);
            compare(ring.visible, false);
        }

        function test_list_row_press_takes_pressed_tone_and_releases() {
            const face = findChild(toggleRow, "listRowFace");
            verify(face !== null);
            button.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => face.color.a === 0, 1000, "an idle row has no tint");
            const was = toggleRow.current;
            mousePress(toggleRow, 20, toggleRow.height / 2);
            tryVerify(() => Qt.colorEqual(face.color, theme.pressed), 1000, "pressing tints the row");
            mouseRelease(toggleRow, 20, toggleRow.height / 2);
            compare(toggleRow.current, !was);
            mouseMove(button, 1, 1);
            tryVerify(() => face.color.a === 0, 1000, "the tint clears after release");
            toggleRow.current = was;
        }

        function test_return_and_enter_activate_buttons_once() {
            pressed.clear();
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(pressed.count, 1, "Return clicks the focused button");
            keyClick(Qt.Key_Enter, Qt.KeypadModifier);
            compare(pressed.count, 2, "so does the keypad's Enter");
            keyClick(Qt.Key_Return, Qt.ControlModifier);
            compare(pressed.count, 2, "a shortcut chord is left to the page");
            const held = {key: Qt.Key_Return, modifiers: Qt.NoModifier, isAutoRepeat: true, accepted: false};
            verify(button.handleActivationKey(held));
            verify(held.accepted, "a repeat is consumed");
            compare(pressed.count, 2, "but a held key does not click again");
            button.enabled = false;
            verify(button.handleActivationKey({key: Qt.Key_Return, modifiers: Qt.NoModifier, isAutoRepeat: false, accepted: false}));
            compare(pressed.count, 2, "a disabled button stays quiet");
            button.enabled = true;
        }

        function test_return_and_enter_flip_a_toggle_row() {
            const before = toggleRow.current;
            toggleRow.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(toggleRow.current, !before);
            keyClick(Qt.Key_Enter, Qt.KeypadModifier);
            compare(toggleRow.current, before);
            const held = {key: Qt.Key_Enter, modifiers: Qt.KeypadModifier, isAutoRepeat: true, accepted: false};
            verify(toggleRow.handleActivationKey(held));
            compare(toggleRow.current, before, "a held key flips nothing");
            verify(!toggleRow.handleActivationKey({key: Qt.Key_Space, modifiers: Qt.NoModifier, isAutoRepeat: false, accepted: false}),
                   "Space keeps the control's own handling");
        }

        function test_mascot_moods() {
            for (const mood of ["calm", "happy", "sleep"]) {
                mascot.mood = mood;
                compare(mascot.asleep, mood === "sleep");
            }
        }

        function test_island_appears_and_opens_for_a_timer() {
            compare(island.active, false);
            countdown.remaining = 300;
            countdown.running = true;
            compare(island.active, true);
            compare(island.clock(countdown.remaining), "05:00");
            const closedWidth = island.targetWidth;
            mouseClick(island.body);
            compare(island.expanded, true);
            const reset = findChild(island, "islandTimerResetPaused");
            verify(reset !== null);
            compare(reset.visible, false, "optional paused state must not show a reset action");
            tryVerify(() => island.targetWidth > closedWidth, 1000, "wider when open: " + island.targetWidth + " vs " + closedWidth);
            tryVerify(() => island.targetHeight > 32, 1000, "taller when open: " + island.targetHeight);
            countdown.cancel();
            compare(island.active, false);
            compare(island.expanded, false, "closes when nothing is left to show");
        }
    }
}
