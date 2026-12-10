// SPDX-License-Identifier: MIT
// Regression checks from the settings-page sweep: what a finger user sees first,
// labels that fit, controls that follow the chosen roundness, and honest state.
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 1100
    height: 900
    Component {
        id: workspaceComponent
        Item {
            width: 1080
            height: 880
            property alias theme: config
            property alias appearance: appearance
            property alias viewport: viewport
            Shell.Config { id: config }
            Shell.FocusScrollView {
                id: viewport
                width: 760
                height: 680
                Shell.AppearanceSettings {
                    id: appearance
                    width: viewport.availableWidth
                    theme: config
                }
            }
        }
    }
    TestCase {
        id: test
        name: "SettingsSweep"
        when: windowShown
        property var workspace
        property var config
        property var store
        function init() {
            failOnWarning(/.*/);
            workspace = createTemporaryObject(workspaceComponent, root);
            verify(workspace !== null);
            config = workspace.theme;
            store = findChild(config, "settingsStore");
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({appearanceMode: "light", animationsEnabled: false, reducedMotion: true}));
            wait(10);
        }
        function flush() {
            for (let i = 0; i < 4 && (config.pendingOptions || config.queuedOptions); i++) {
                if (config.pendingOptions) store.finishSave();
                wait(0);
            }
            compare(config.pendingOptions, null);
            compare(config.queuedOptions, null);
        }
        function control(name) {
            const item = findChild(workspace.appearance, name);
            verify(item !== null, name + " exists");
            return item;
        }
        function visibleTexts(item, found) {
            if (!item || item.visible === false) return found;
            if (typeof item.truncated === "boolean" && typeof item.text === "string" && item.text !== "")
                found.push(item);
            const children = item.children || [];
            for (let i = 0; i < children.length; ++i) visibleTexts(children[i], found);
            const content = item.contentItem;
            if (content && content !== item && children.indexOf(content) < 0) visibleTexts(content, found);
            return found;
        }
        function truncatedLabels(item) {
            return visibleTexts(item, []).filter(text => text.truncated).map(text => text.text);
        }
        function sectionData() {
            return [{tag: "appearance-760", section: "appearance", width: 760}, {tag: "appearance-1040", section: "appearance", width: 1040},
                    {tag: "widgets-760", section: "widgets", width: 760}, {tag: "island-760", section: "island", width: 760},
                    {tag: "island-1040", section: "island", width: 1040}, {tag: "profiles-760", section: "profiles", width: 760},
                    {tag: "behavior-760", section: "behavior", width: 760}, {tag: "behavior-1040", section: "behavior", width: 1040}];
        }

        function test_default_look_is_named_and_edits_become_a_custom_mix() {
            compare(control("activeThemeName").text, "기본", "an untouched install is not called a custom mix");
            config.applyThemeRecipe("custard-pudding"); flush();
            compare(control("activeThemeName").text, "커스터드 푸딩");
            verify(control("activeThemeDetail").text.indexOf("푸딩") >= 0, "the detail line names the real material");
            config.setOption("glossStrength", 95); flush();
            compare(control("activeThemeName").text, "나만의 조합");
            config.resetCustomization(); flush();
            compare(control("activeThemeName").text, "기본");
            // A colour typed earlier does not count while the palette colours are in use.
            config.setOptions({customAccent: "#123456", colorMode: "palette"}); flush();
            compare(control("activeThemeName").text, "기본");
        }
        function test_display_mode_and_first_themes_are_visible_without_scrolling() {
            const mode = control("appearanceMode");
            const card = control("themeRecipe_custard-pudding");
            const viewport = workspace.viewport;
            // The Atelier gallery puts the combine-board button, scope selector, search
            // and filters above the cards. The mode and gallery switches stay on the first
            // screen; the cards follow within a short scroll instead of fitting entirely.
            for (const name of [mode.objectName, "themeStudioMode", "themeDraftStart", "recipeScopeSelector"]) {
                const item = control(name);
                const point = item.mapToItem(viewport, 0, 0);
                verify(point.y >= 0 && point.y + Math.min(item.height, 80) <= viewport.height,
                       name + " is on the first screen (" + point.y + ")");
            }
            const cardTop = card.mapToItem(viewport, 0, 0).y;
            verify(cardTop >= 0 && cardTop < viewport.height + 160,
                   card.objectName + " is within a short scroll of the first screen (" + cardTop + ")");
            mode.chooseIndex(2);
            compare(config.editingOptions.appearanceMode, "dark");
        }
        function test_hero_actions_fit_narrow_and_large_type() {
            config.applyOptions(config.normalized({appearanceMode: "light", textScale: 1.3,
                animationsEnabled: false, reducedMotion: true, highContrast: true}));
            config.applyThemeRecipe("custard-pudding"); flush();
            config.applyThemeRecipe("vanilla-souffle"); flush();
            for (const width of [760, 390, 300]) {
                workspace.viewport.width = width;
                wait(50);
                const undo = control("undoTheme");
                const save = control("saveThemeCombination");
                const actions = control("themeHeroActions");
                verify(undo.enabled);
                verify(undo.label.indexOf("되돌리기") >= 0);
                for (const action of [undo, save]) {
                    verify(action.width >= 48 && action.height >= 48);
                    const origin = action.mapToItem(actions, 0, 0);
                    verify(origin.x >= -1 && origin.x + action.width <= actions.width + 1);
                    compare(truncatedLabels(action).join(" | "), "");
                }
                if (undo.text !== undo.label) {
                    verify(control("themeUndoTarget").visible);
                    compare(control("themeUndoTarget").text, undo.label);
                }
            }
        }
        function test_evening_hours_live_next_to_the_mode() {
            const hours = findChild(workspace.appearance, "nightStartHourSlider");
            verify(hours !== null);
            verify(!hours.visible || hours.width === 0 || !hours.parent.parent.visible, "hidden unless evening is chosen");
            config.applyOptions(config.normalized({appearanceMode: "evening", nightStartHour: 7, nightEndHour: 7}));
            wait(20);
            verify(control("eveningHoursNote").visible, "equal start and end explain why nothing darkens");
            const mode = control("appearanceMode").mapToItem(workspace.appearance, 0, 0);
            const slider = hours.mapToItem(workspace.appearance, 0, 0);
            verify(slider.y > mode.y && slider.y - mode.y < 200, "evening hours appear right under the mode switch");
        }
        function test_cards_and_chips_follow_the_chosen_roundness() {
            config.applyOptions(config.normalized({surfaceRoundness: 8}));
            wait(20);
            const card = control("themeRecipe_custard-pudding");
            verify(card.background.radius <= 8, "recipe card radius " + card.background.radius);
            verify(control("recipeFilter_all").background.radius <= 8);
            config.applyOptions(config.normalized({surfaceRoundness: 40}));
            wait(20);
            verify(card.background.radius >= 16, "rounder setting makes rounder cards");
        }
        function test_decoration_choices_show_their_ornament() {
            findChild(workspace.appearance, "themeStudio").mode = "mix";
            wait(20);
            const sample = findChild(control("decoration_hearts"), "decorationSample");
            verify(sample !== null);
            verify(sample.width >= 100 && sample.height >= 72, "large enough for MaterialDecoration to paint ornaments");
            compare(sample.ornament, "hearts");
        }
        function test_labels_fit_data() { return sectionData(); }
        function test_labels_fit(data) {
            workspace.viewport.width = data.width;
            workspace.appearance.selectedSection = data.section;
            if (data.section === "appearance") findChild(workspace.appearance, "themeStudio").mode = "recipes";
            wait(50);
            compare(truncatedLabels(workspace.appearance).join(" | "), "");
            if (data.section === "appearance") {
                findChild(workspace.appearance, "themeStudio").mode = "mix";
                wait(50);
                compare(truncatedLabels(workspace.appearance).join(" | "), "");
            }
        }
        function test_no_status_line_duplicates_the_sheet_footer() {
            // The sheet footer already shows settingsMessage under every page.
            config.settingsMessage = "테마를 적용했습니다.";
            for (const section of ["appearance", "profiles"]) {
                workspace.appearance.selectedSection = section;
                wait(20);
                const shown = visibleTexts(workspace.appearance, []).filter(text => text.text === config.settingsMessage);
                compare(shown.length, 0, section + " does not repeat the footer message");
            }
        }
        function test_saved_preset_delete_needs_a_second_tap() {
            workspace.appearance.selectedSection = "profiles";
            verify(config.saveProfile("아침")); flush();
            wait(20);
            const remove = control("deleteProfile_아침");
            mouseClick(remove);
            compare(config.editingOptions.customProfiles.length, 1, "one stray tap does not delete");
            compare(remove.text, "삭제 확인");
            mouseClick(remove);
            compare(config.editingOptions.customProfiles.length, 0);
        }
        function test_preset_undo_sits_above_the_presets() {
            workspace.appearance.selectedSection = "profiles";
            wait(20);
            const bar = control("presetUndoBar");
            verify(!bar.visible, "nothing to undo yet");
            mouseClick(control("preset_focus"));
            flush();
            waitForRendering(workspace.appearance);
            verify(bar.visible);
            const barY = bar.mapToItem(workspace.appearance, 0, 0).y;
            verify(barY < control("preset_focus").mapToItem(workspace.appearance, 0, 0).y);
            mouseClick(control("undoCustomization"));
            flush();
            compare(config.flavour, "Strawberry");
            tryVerify(() => !bar.visible, 1000, "the bar leaves once the undo is saved");
        }
        function test_backup_is_a_secondary_level() {
            workspace.appearance.selectedSection = "profiles";
            wait(20);
            verify(!control("backupSection").visible);
            mouseClick(control("backupToggle"));
            verify(control("backupSection").visible);
        }
        function test_widget_board_choices_follow_the_board_switch() {
            workspace.appearance.selectedSection = "widgets";
            config.applyOptions(config.normalized({desktopWidget: false}));
            wait(20);
            compare(control("widgetBoardChoices").enabled, false, "board-only choices are visibly off");
            compare(control("widgetBoardLayout").enabled, false);
            compare(control("tasksShowCompleted").enabled, true, "task and calendar choices still apply elsewhere");
            config.applyOptions(config.normalized({desktopWidget: true}));
            wait(20);
            compare(control("widgetBoardChoices").enabled, true);
        }
        function test_widgets_left_out_for_lack_of_room_are_named() {
            workspace.appearance.selectedSection = "widgets";
            config.applyOptions(config.normalized({desktopWidget: true, widgetEnabled: ["clock", "tasks", "weather"]}));
            wait(20);
            compare(control("widgetOverflowNote").visible, false);
            // Reported by a screen's desktop board; runtime only, never saved.
            const owner = config.allocateWidgetLayoutOwner();
            const report = {width:1000,height:600,columns:1,compact:false,autoCompact:false,
                cards:[{id:"clock",x:0,y:0,width:368,height:150}],omitted:["weather","tasks"]};
            const writes = store.writeCount;
            config.reportWidgetLayout("DP-1",report,owner);
            wait(20);
            const note = control("widgetOverflowNote");
            compare(note.visible, true);
            // Named in the user's order, which is also the order they come back in.
            verify(note.text.indexOf("할 일, 날씨") >= 0, note.text);
            compare(control("widgetToggle_weather").note, "자리 없음");
            compare(control("widgetToggle_clock").note, "");
            verify(!("widgetOverflow" in config.currentOptions()), "the overflow is not a setting");
            config.releaseWidgetLayout("DP-1",owner);
            // A delayed report from the retired board must not bring the warning back.
            config.reportWidgetLayout("DP-1",report,owner);
            wait(20);
            compare(control("widgetOverflowNote").visible, false);
            compare(control("widgetToggle_weather").note, "");
            compare(store.writeCount,writes);
        }
        function test_widget_rows_survive_unrelated_edits() {
            workspace.appearance.selectedSection = "widgets";
            wait(20);
            const clock = control("widgetToggle_clock");
            const memo = control("widgetToggle_memo");
            memo.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            verify(config.editingOptions.widgetEnabled.indexOf("memo") >= 0);
            flush();
            compare(control("widgetToggle_clock"), clock, "toggling one widget does not rebuild every row");
            verify(control("widgetToggle_memo").activeFocus, "the switch keeps keyboard focus");
            config.setOption("widgetSize", "compact"); flush();
            compare(control("widgetToggle_clock"), clock);
            mouseClick(control("widgetDown_clock"));
            flush();
            compare(config.widgetOrder[1], "clock", "moving still reorders the rows");
        }
        function test_save_look_inline() {
            const trigger = control("saveThemeCombination");
            const field = control("inlineProfileName");
            compare(trigger.text, "이 모습 저장");
            verify(!field.visible);
            mouseClick(trigger);
            compare(workspace.appearance.selectedSection, "appearance");
            tryVerify(() => field.activeFocus, 1000);
            verify(!control("saveInlineProfile").enabled);
            field.text = "  아침 테마  ";
            keyClick(Qt.Key_Return);
            flush();
            compare(config.customProfiles.length, 1);
            compare(config.customProfiles[0].name, "아침 테마");
            verify(!field.visible);
            verify(trigger.activeFocus);
        }
        function test_section_labels_and_aliases() {
            const tabs = control("customizationSections");
            compare(tabs.options.map(option => option[1]).join(", "),
                "테마, 바탕 화면 카드, 진행 중인 일, 화면 동작, 저장한 꾸밈");
            verify(control("fontChoice").visible);
            compare(findChild(workspace.appearance, "animationsToggle"), null,
                    "unvisited behavior controls are not constructed");
            mouseClick(tabs.itemAt(3));
            compare(workspace.appearance.selectedSection, "behavior");
            verify(control("animationsToggle").visible);
            compare(control("openMotionSettings").text, "움직임 자세히");
            compare(control("dockAutoHideToggle").text, "앱 바 자동 숨기기");
            verify(!control("fontChoice").visible);
            tabs.itemAt(3).forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Left);
            compare(workspace.appearance.selectedSection, "island");
            verify(tabs.itemAt(2).activeFocus);
            workspace.appearance.selectedSection = "presets";
            compare(tabs.currentIndex, 4);
            verify(control("presetScope").visible);
            workspace.appearance.selectedSection = "motion";
            compare(tabs.currentIndex, 3);
            verify(control("graphicsQuality").visible);
        }
        function test_scope_and_reset_confirmation() {
            workspace.appearance.selectedSection = "profiles";
            config.setOption("flavour", "Mint"); flush();
            compare(control("presetScope").text, "모양과 카드만 바꿉니다");
            verify(control("presetScopeDetails").text.indexOf("메모·할 일과 사용 설정은 그대로") >= 0);
            verify(!control("presetScopeDetails").visible);
            mouseClick(control("presetScopeToggle"));
            verify(control("presetScopeDetails").visible);
            const backup = control("backupToggle");
            backup.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            const reset = control("resetCustomization");
            reset.forceActiveFocus(Qt.TabFocusReason);
            verify(reset.strong);
            keyClick(Qt.Key_Space);
            compare(config.editingOptions.flavour, "Mint");
            compare(reset.text, "기본값으로 되돌리기 확인");
            keyClick(Qt.Key_Space);
            flush();
            compare(config.flavour, "Strawberry");
            verify(control("undoCustomization").visible);
        }
        function test_clock_card_quick_action() {
            workspace.appearance.selectedSection = "widgets";
            config.applyOptions(config.normalized({desktopWidget: false, widgetEnabled: []}));
            const quick = control("enableClockCard");
            verify(!quick.visible);
            compare(control("desktopWidgetToggle").note, "");
            compare(control("desktopWidgetToggle").Accessible.description, "끄면 바탕 화면에 카드를 놓지 않습니다");
            config.setOption("desktopWidget", true); flush();
            verify(quick.visible);
            mouseClick(quick);
            compare(config.editingOptions.widgetEnabled.join(","), "clock");
            verify(!quick.visible);
            flush();
            compare(config.widgetEnabled.join(","), "clock");
        }
        function test_quick_second_tap_on_gesture_switch_is_not_lost() {
            workspace.appearance.selectedSection = "behavior";
            const toggle = control("touchGesturesToggle");
            verify(config.touchGesturesEnabled);
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(config.editingOptions.touchGesturesEnabled, false);
            compare(toggle.current, false, "the switch shows the requested state at once");
            // Second tap while the first write is still pending.
            keyClick(Qt.Key_Space);
            compare(config.editingOptions.touchGesturesEnabled, true, "the second tap flips it back");
            flush();
            compare(config.touchGesturesEnabled, true);
        }
    }
}
