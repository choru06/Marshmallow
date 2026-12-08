// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell
import "shell/motion.js" as Recipes

Item {
    id: root
    width: 800
    height: 650
    Component { id: configComponent; Shell.Config {} }
    Component {
        id: behaviorComponent
        Shell.AppearanceSettings { width: root.width; selectedSection: "behavior" }
    }
    Component { id: studioComponent; Shell.MotionSettings { anchors.fill: parent } }

    TestCase {
        id: tests
        name: "MotionStudio"
        when: windowShown
        property var config: null
        property var studio: null
        function init() {
            failOnWarning(/.?/);
            TestFileStore.reset();
            root.width = 800;
            root.height = 650;
            TestFileStore.reset();
            config = createTemporaryObject(configComponent, root);
            verify(config !== null);
            studio = createTemporaryObject(studioComponent, root, {theme: config});
            verify(studio !== null);
            // Fine tuning is a second level; these tests drive its sliders.
            studio.tuningOpen = true;
            waitForRendering(studio);
        }
        function cleanup() {
            if (studio) studio.destroy();
            if (config) config.destroy();
            studio = null;
            config = null;
            wait(0);
        }
        function part(name) {
            const item = findChild(studio, name);
            verify(item !== null, name + " exists");
            return item;
        }
        function settleSettings() {
            tryVerify(() => !config.savingSettings, 2000);
            wait(0);
        }
        function show(item) {
            // Saved cards and the customization hint can change the column's
            // height in the same turn. Let its layout settle before scrolling.
            settleSettings();
            wait(20);
            const scroll = part("motionSettingsScroll");
            let ancestor = item.parent;
            while (ancestor && ancestor !== scroll.contentItem) ancestor = ancestor.parent;
            if (!ancestor) return;
            if (!scroll.visible) studio.returnToAdjustments();
            wait(0);
            const point = item.mapToItem(scroll.contentItem, 0, 0);
            scroll.contentY = Math.max(0, Math.min(scroll.contentHeight - scroll.height, point.y - 8));
            wait(30);
        }
        function tap(name) {
            const item = part(name);
            show(item);
            mouseClick(item);
            settleSettings();
        }
        function test_base_and_texture_are_independent() {
            tap("motionDessert-pudding");
            compare(config.motionDessert, "pudding");
            tap("motionBase-apple");
            compare(config.motionBase, "apple");
            compare(config.motionDessert, "pudding");
            tap("motionDessert-jelly");
            compare(config.motionBase, "apple");
            compare(config.motionDessert, "jelly");
        }
        function test_preset_selection_preserves_accessibility_choices() {
            config.setOption("reducedMotion", true);
            config.setOption("animationsEnabled", false);
            tap("motionBase-oneui");
            tap("motionDessert-mochi");
            compare(config.reducedMotion, true);
            compare(config.animationsEnabled, false);
        }
        function test_parallax_preview_and_economy_fallback() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            config.setMotionOption("gestureParallax", 1);
            settleSettings();
            const sample = part("motionGesturePreview");
            sample.replay(0);
            sample.seek(0);
            verify(Math.abs(sample.layerOffset) > 0 && Math.abs(sample.layerOffset) <= 8);
            sample.seek(1);
            compare(sample.layerOffset, 0);
            config.setMotionOption("motionQuality", "economy");
            settleSettings();
            sample.replay(0);
            sample.seek(0);
            compare(sample.layerOffset, 0);
            verify(sample.style.spatial);
        }
        function test_keyframe_editor_commits_both_points_as_one_recipe_change() {
            config.setMotionOption("curve", "keyframes");
            settleSettings();
            const editor = part("motionCustomCurveEditor");
            const input = part("motionCurveEditorInput");
            show(input);
            verify(editor.visible && editor.keyframeMode);
            const p = editor.points;
            mousePress(input, editor.plotX(p[0]), editor.plotY(p[1]));
            mouseMove(input, editor.plotX(0.35), editor.plotY(-0.15), 30, Qt.LeftButton);
            compare(config.motionValue("keyframeValue1"), 0.45);
            mouseRelease(input, editor.plotX(0.35), editor.plotY(-0.15));
            settleSettings();
            fuzzyCompare(config.motionValue("keyframeTime1"), 0.35, 0.02);
            fuzzyCompare(config.motionValue("keyframeValue1"), -0.15, 0.02);
            config.undoMotion();
            settleSettings();
            compare(config.motionValue("keyframeValue1"), 0.45);
        }
        function test_timeline_editor_add_drag_remove_and_atomic_history() {
            config.setMotionOption("curve", "timeline");
            settleSettings();
            const editor = part("motionCustomCurveEditor");
            const input = part("motionCurveEditorInput");
            compare(editor.handleCount,3);
            const before = editor.points.slice();
            tap("motionTimelineAdd");
            compare(editor.handleCount,4);
            const added = editor.points.slice();
            config.undoMotion();
            settleSettings();
            compare(editor.points,before);
            config.redoMotion();
            settleSettings();
            compare(editor.points,added);
            show(input);
            mousePress(input,editor.plotX(added[0]),editor.plotY(added[1]));
            mouseMove(input,editor.plotX(0.12),editor.plotY(-0.1),30,Qt.LeftButton);
            compare(config.motionValue("timelineValue1"),added[1]);
            mouseRelease(input,editor.plotX(0.12),editor.plotY(-0.1));
            settleSettings();
            fuzzyCompare(config.motionValue("timelineTime1"),0.12,0.02);
            fuzzyCompare(config.motionValue("timelineValue1"),-0.1,0.02);
            tap("motionTimelineRemove");
            compare(editor.handleCount,3);
            verify(editor.points[0]>0.12);
            config.undoMotion();
            settleSettings();
            compare(editor.handleCount,4);
            fuzzyCompare(editor.points[1],-0.1,0.02);
        }
        function test_rotation_and_opacity_track_selection() {
            config.setMotionOption("curve","timeline");
            settleSettings();
            const editor=part("motionCustomCurveEditor");
            editor.trackAxis="opacity";
            const base=editor.points.slice();
            verify(base[1]>0 && base[1]<1);
            const edited=base.slice();
            edited[1]=0.85; edited[3]=0.2;
            config.setMotionTimeline(edited,"opacity");
            settleSettings();
            verify(editor.independent);
            compare(editor.points[1],editor.points[3]);
            editor.trackAxis="rotation";
            config.setMotionOption("timelineEntryRotation",6);
            settleSettings();
            const preview=part("motionPreview");
            preview.mode="dock";
            preview.replay();
            verify(Math.abs(preview.poseRotation)>0);
            tryCompare(preview,"playing",false,2500);
            compare(preview.poseRotation,0);
        }
        function test_precision_key_buttons_support_linked_and_detached_tracks() {
            config.setMotionOption("curve","timeline");
            settleSettings();
            const editor=part("motionCustomCurveEditor");
            const original=editor.points.slice();
            tap("motionPrecision-next");
            compare(editor.precisionIndex,2);
            tap("motionPrecision-timePlus");
            fuzzyCompare(editor.points[2],original[2]+0.01,0.000001);
            tap("motionPrecision-valueMinus");
            fuzzyCompare(editor.points[3],original[3]-0.01,0.000001);
            config.undoMotion();
            settleSettings();
            fuzzyCompare(editor.points[3],original[3],0.000001);
            const master=editor.points.slice();
            editor.trackAxis="x";
            compare(part("motionPrecision-timePlus").enabled,false);
            tap("motionPrecision-valueMinus");
            verify(editor.independent);
            fuzzyCompare(editor.points[1],master[1]-0.01,0.000001);
            tap("motionTimelineTimeLink");
            verify(editor.detached);
            tap("motionPrecision-timePlus");
            fuzzyCompare(editor.points[0],master[0]+0.01,0.000001);
            editor.trackAxis="master";
            compare(editor.points,master);
            // The visible selected handle and remove action must agree.
            editor.selectedHandle=-1;
            compare(editor.precisionIndex,0);
            tap("motionTimelineRemove");
            compare(editor.points[0],master[2]);
            config.undoMotion(); settleSettings();
            compare(editor.points,master);
            root.width=360;
            waitForRendering(studio);
            const button=part("motionPrecision-valuePlus");
            show(button);
            verify(button.width>=48 && button.height>=48);
            const pos=button.mapToItem(studio,0,0);
            verify(pos.x>=0 && pos.x+button.width<=studio.width+1);
        }
        function test_detached_timeline_editor_add_drag_and_undo() {
            config.setMotionOption("curve","timeline");
            settleSettings();
            const editor=part("motionCustomCurveEditor"), input=part("motionCurveEditorInput");
            const master=editor.points.slice();
            editor.trackAxis="x";
            config.setMotionTimeline(editor.points,"x");
            settleSettings();
            tap("motionTimelineTimeLink");
            verify(editor.detached);
            tap("motionTimelineAdd");
            compare(editor.handleCount,4);
            const old=editor.points.slice();
            show(input);
            mousePress(input,editor.plotX(old[0]),editor.plotY(old[1]));
            mouseMove(input,editor.plotX(0.12),editor.plotY(-0.1),30,Qt.LeftButton);
            mouseRelease(input,editor.plotX(0.12),editor.plotY(-0.1));
            settleSettings();
            fuzzyCompare(editor.points[0],0.12,0.02);
            editor.trackAxis="master";
            compare(editor.points,master);
            editor.trackAxis="x";
            tap("motionTimelineTimeLink");
            verify(!editor.detached);
            compare(editor.handleCount,3);
            config.undoMotion();
            settleSettings();
            verify(editor.detached);
            compare(editor.handleCount,4);
            fuzzyCompare(editor.points[0],0.12,0.02);
        }
        function test_independent_timeline_track_edit_and_link_history() {
            config.setMotionOption("curve","timeline");
            settleSettings();
            const editor=part("motionCustomCurveEditor"), input=part("motionCurveEditorInput");
            const master=editor.points.slice();
            editor.trackAxis="x";
            compare(editor.points,master);
            show(input);
            mousePress(input,editor.plotX(master[0]),editor.plotY(master[1]));
            mouseMove(input,editor.plotX(0.1),editor.plotY(-0.15),30,Qt.LeftButton);
            mouseRelease(input,editor.plotX(0.1),editor.plotY(-0.15));
            settleSettings();
            verify(editor.independent);
            compare(editor.points[0],master[0]);
            fuzzyCompare(editor.points[1],-0.15,0.02);
            editor.trackAxis="master";
            compare(editor.points,master);
            editor.trackAxis="x";
            tap("motionTimelineTrackLink");
            compare(editor.independent,false);
            compare(editor.points,master);
            config.undoMotion();
            settleSettings();
            verify(editor.independent);
            fuzzyCompare(editor.points[1],-0.15,0.02);
        }
        function test_custom_bezier_editor_commits_control_points_together() {
            config.setMotionOption("curve", "custom");
            settleSettings();
            const editor = part("motionCustomCurveEditor");
            const input = part("motionCurveEditorInput");
            show(input);
            verify(editor.visible && editor.enabled);
            const p = editor.points;
            mousePress(input, editor.plotX(p[0]), editor.plotY(p[1]));
            mouseMove(input, editor.plotX(0.15), editor.plotY(0.25), 30, Qt.LeftButton);
            compare(config.motionValue("curveY1"), 0.7, "drag must not persist every frame");
            mouseRelease(input, editor.plotX(0.15), editor.plotY(0.25));
            settleSettings();
            fuzzyCompare(config.motionValue("curveX1"), 0.15, 0.02);
            fuzzyCompare(config.motionValue("curveY1"), 0.25, 0.02);
            verify(config.canUndoMotion);
            config.undoMotion();
            settleSettings();
            fuzzyCompare(config.motionValue("curveY1"), 0.7, 0.001);
            config.setOption("reducedMotion", true);
            settleSettings();
            compare(editor.enabled, false);
        }
        function test_individual_reset_and_changed_filter() {
            config.setMotionOption("gestureMass", 1.8);
            config.setMotionOption("gestureStiffness", 1.5);
            settleSettings();
            tap("motionChangedOnly");
            verify(studio.changedOnly);
            verify(part("motion-gestureMass").visible);
            verify(!part("motion-gestureResistance").visible);
            tap("motionReset-gestureMass");
            compare(config.motionValue("gestureMass"), 1);
            compare(config.motionValue("gestureStiffness"), 1.5);
            verify(!part("motion-gestureMass").visible);
            verify(config.canUndoMotion);
            config.undoMotion();
            settleSettings();
            compare(config.motionValue("gestureMass"), 1.8);
            verify(part("motion-gestureMass").visible);
        }
        function test_recipe_exchange_saves_without_applying_and_rejects_duplicates() {
            config.setMotionOption("gestureMass", 1.8);
            settleSettings();
            part("motionRecipeName").text = "교환 조합";
            tap("motionExchangeToggle");
            tap("motionExportRecipe");
            const editor = part("motionRecipeExchange");
            const exported = editor.text;
            verify(exported.includes("marshmallow-motion-recipe"));
            config.resetMotionOption("gestureMass");
            settleSettings();
            tap("motionImportRecipe");
            compare(config.motionRecipes.length, 1);
            compare(config.motionRecipes[0].motionOverrides.gestureMass, 1.8);
            compare(config.motionValue("gestureMass"), 1);
            verify(!config.importMotionRecipe(exported));
            compare(config.motionRecipes.length, 1);
            config.applyMotionRecipe(0);
            settleSettings();
            compare(config.motionValue("gestureMass"), 1.8);
        }
        function test_keyboard_slider_updates_saved_custom_value() {
            const speed = part("motion-speed");
            show(speed);
            speed.forceActiveFocus(Qt.TabFocusReason);
            const before = config.motionValue("speed");
            keyClick(Qt.Key_Right);
            settleSettings();
            verify(config.motionValue("speed") > before);
            verify(config.motionCustomized);
            compare(speed.value, config.motionValue("speed"));
        }
        function test_keyboard_slider_takes_large_steps_ends_and_tells_its_value() {
            const speed = part("motion-speed");
            show(speed);
            speed.forceActiveFocus(Qt.TabFocusReason);
            verify(speed.Accessible.description.indexOf("1×, 0.5×부터 2×까지") === 0, speed.Accessible.description);
            verify(speed.Accessible.description.indexOf("모든 전환") > 0, "the explanation stays");
            keyClick(Qt.Key_Right, Qt.ShiftModifier);
            settleSettings();
            fuzzyCompare(config.motionValue("speed"), 1.2, 0.001);
            keyClick(Qt.Key_End);
            settleSettings();
            fuzzyCompare(config.motionValue("speed"), 2, 0.001);
            keyClick(Qt.Key_PageUp);
            settleSettings();
            fuzzyCompare(config.motionValue("speed"), 2, 0.001);
            keyClick(Qt.Key_Home);
            settleSettings();
            fuzzyCompare(config.motionValue("speed"), 0.5, 0.001);
            fuzzyCompare(speed.value, 0.5, 0.001);
            verify(speed.visualFocus);
            const ring = speed.background.children[0];
            compare(ring.border.width, 2, "keyboard focus is drawn");
        }
        function test_keyboard_focus_reveals_an_offscreen_control() {
            root.height = 360;
            waitForRendering(studio);
            const slider = part("motion-ambientFactor");
            const scroll = part("motionSettingsScroll");
            scroll.contentY = 0;
            slider.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => scroll.contentY > 0);
            const point = slider.mapToItem(scroll, 0, 0);
            verify(point.y >= 0 && point.y + slider.height <= scroll.height);
        }
        function test_slider_touch_commits_when_released() {
            const strength = part("motion-motionStrength");
            show(strength);
            const original = config.motionValue("motionStrength");
            const finger = touchEvent(strength);
            finger.press(0, strength, strength.width / 2, strength.height / 2).commit();
            wait(20);
            finger.move(0, strength, strength.width - 14, strength.height / 2).commit();
            compare(config.motionValue("motionStrength"), original, "dragging does not write every frame");
            finger.release(0, strength, strength.width - 14, strength.height / 2).commit();
            settleSettings();
            verify(config.motionValue("motionStrength") > original);
            compare(strength.value, config.motionValue("motionStrength"));
        }
        function test_recipe_chips_show_the_pending_choice_with_the_switches() {
            TestFileStore.deferWrites = true;
            verify(config.applyStyle("apple"));
            tryVerify(() => TestFileStore.pending.length === 1);
            verify(part("motionBase-apple").selected, "the chosen base shows at once, like the switches");
            compare(part("motionBase-house").selected, false);
            compare(config.motionBase, "house", "nothing is applied before the write lands");
            TestFileStore.finishOne();
            settleSettings();
            TestFileStore.deferWrites = false;
            verify(config.applyStyle("house"));
            settleSettings();
        }
        function test_slider_keeps_latest_thumb_until_save_finishes_or_fails() {
            const speed = part("motion-speed");
            show(speed);
            speed.forceActiveFocus(Qt.TabFocusReason);
            const original = config.motionValue("speed");
            TestFileStore.deferWrites = true;
            keyClick(Qt.Key_Right);
            const first = speed.value;
            verify(first > original);
            tryVerify(() => TestFileStore.pending.length === 1);
            wait(40);
            compare(speed.value, first);
            compare(config.motionValue("speed"), original);
            keyClick(Qt.Key_Right);
            const latest = speed.value;
            verify(latest > first);
            TestFileStore.finishOne();
            tryVerify(() => TestFileStore.pending.length === 1);
            compare(config.motionValue("speed"), first);
            compare(speed.value, latest, "an older successful write must not rewind a newer thumb position");
            TestFileStore.finishOne();
            settleSettings();
            compare(speed.value, latest);
            compare(config.motionValue("speed"), latest);
            keyClick(Qt.Key_Right);
            const attempted = speed.value;
            tryVerify(() => TestFileStore.pending.length === 1);
            wait(30);
            compare(speed.value, attempted);
            TestFileStore.failWrites = true;
            TestFileStore.finishOne();
            settleSettings();
            compare(config.motionValue("speed"), latest);
            compare(speed.value, latest, "only a completed failure rolls the thumb back");
            TestFileStore.failWrites = false;
            TestFileStore.deferWrites = false;
        }
        function test_raw_auto_and_custom_style_choices_remain_selectable() {
            tap("motionChoice-entryStyle-slide");
            compare(config.motionValue("entryStyle"), "slide");
            tap("motionChoice-entryStyle-auto");
            compare(config.motionValue("entryStyle"), "auto");
            tap("motionChoice-curve-snappy");
            compare(config.motionValue("curve"), "snappy");
        }
        function test_reduced_motion_disables_spatial_controls_without_erasing_them() {
            config.setMotionOption("motionDistance", 32);
            config.setOption("reducedMotion", true);
            settleSettings();
            compare(part("motion-motionDistance").enabled, false);
            compare(part("motion-speed").enabled, true);
            compare(config.motionValue("motionDistance"), 32);
            config.setOption("reducedMotion", false);
            settleSettings();
            compare(part("motion-motionDistance").enabled, true);
            compare(config.motionValue("motionDistance"), 32);
        }
        function test_recipe_save_apply_overwrite_and_remove() {
            config.applyStyle("material");
            config.applyDessert("sorbet");
            config.setMotionOption("elasticity", 1.4);
            part("motionRecipeName").text = "산뜻한 오후";
            tap("motionSaveRecipe");
            compare(config.motionRecipes.length, 1);
            compare(config.motionRecipes[0].name, "산뜻한 오후");
            config.applyStyle("fluent");
            tap("motionApplyRecipe-0");
            compare(config.motionBase, "material");
            compare(config.motionDessert, "sorbet");
            compare(config.motionValue("elasticity"), 1.4);
            config.applyDessert("macaron");
            tap("motionSaveRecipe");
            compare(config.motionRecipes.length, 1, "the same name replaces its own slot");
            compare(config.motionRecipes[0].motionDessert, "macaron");
            tap("motionRemoveRecipe-0");
            compare(config.motionRecipes.length, 1, "one stray tap does not delete a saved recipe");
            compare(part("motionRemoveRecipe-0").text, "삭제 확인");
            tap("motionRemoveRecipe-0");
            compare(config.motionRecipes.length, 0);
        }
        function test_switch_taps_during_a_pending_write_are_not_lost() {
            TestFileStore.deferWrites = true;
            compare(findChild(studio, "studioAnimationsToggle"), null);
            compare(findChild(studio, "studioReducedMotionToggle"), null);
            const behavior = createTemporaryObject(behaviorComponent, studio, {theme: config});
            verify(behavior !== null);
            const animations = findChild(behavior, "animationsToggle");
            verify(animations.visible);
            animations.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(config.editingOptions.animationsEnabled, false);
            compare(animations.current, false, "the switch shows the requested state");
            keyClick(Qt.Key_Space);
            compare(config.editingOptions.animationsEnabled, true, "a second tap during the write flips it back");
            TestFileStore.deferWrites = false;
            while (TestFileStore.pending.length) { TestFileStore.finishOne(); wait(0); }
            settleSettings();
            compare(config.animationsEnabled, true);
        }
        function test_initial_folded_tuning_defers_slider_groups() {
            const fresh = createTemporaryObject(studioComponent, root, {theme: config});
            verify(fresh !== null);
            compare(fresh.tuningOpen, false);
            verify(findChild(fresh, "motionControlGroups") !== null);
            compare(findChild(fresh, "motion-speed"), null);
            compare(findChild(fresh, "motion-motionStrength"), null);
            fresh.tuningOpen = true;
            tryVerify(() => findChild(fresh, "motion-speed") !== null);
            const slider = findChild(fresh, "motion-speed");
            fresh.tuningOpen = false;
            compare(findChild(fresh, "motion-speed"), slider);
            fresh.tuningOpen = true;
            compare(findChild(fresh, "motion-speed"), slider);
            compare(slider.value, config.motionValue("speed"));
        }
        function test_fine_tuning_is_a_second_level() {
            studio.tuningOpen = false;
            waitForRendering(studio);
            verify(!part("motionControlGroups").visible, "sliders stay folded until asked for");
            const toggle = part("motionTuningToggle");
            verify(toggle.width >= 48 && toggle.height >= 48);
            tap("motionTuningToggle");
            verify(studio.tuningOpen);
            verify(part("motion-speed").visible);
        }
        function test_choice_cards_are_compact_names() {
            const card = part("motionBase-house");
            verify(card.height <= 72, "a rhythm card is a name, not a paragraph (" + card.height + ")");
            compare(card.Accessible.description.length > 0, true, "the description remains for assistive tech");
        }
        function test_loading_a_recipe_updates_its_edit_name_after_success() {
            config.applyStyle("apple");
            config.saveMotionRecipe("폭신한 A");
            settleSettings();
            config.applyStyle("fluent");
            config.saveMotionRecipe("가벼운 B");
            settleSettings();
            part("motionRecipeName").text = "가벼운 B";
            TestFileStore.deferWrites = true;
            studio.loadRecipe(0);
            tryVerify(() => TestFileStore.pending.length === 1);
            compare(part("motionRecipeName").text, "가벼운 B", "pending writes must not claim to have loaded");
            TestFileStore.finishOne();
            settleSettings();
            TestFileStore.deferWrites = false;
            compare(part("motionRecipeName").text, "폭신한 A");
            verify(part("motionSaveRecipe").text.includes("폭신한 A"));
            verify(part("motionSaveRecipe").text.includes("변경 저장"));
            config.setMotionOption("elasticity", 1.7);
            tap("motionSaveRecipe");
            compare(config.motionRecipes[0].motionOverrides.elasticity, 1.7);
            compare(config.motionRecipes[1].motionBase, "fluent");
            compare(config.motionRecipes[1].motionOverrides.elasticity, undefined);
        }
        function test_failed_recipe_load_keeps_the_previous_name_and_values() {
            config.applyStyle("apple");
            config.saveMotionRecipe("불러올 조합");
            settleSettings();
            config.applyStyle("fluent");
            settleSettings();
            part("motionRecipeName").text = "작성 중인 이름";
            TestFileStore.failWrites = true;
            studio.loadRecipe(0);
            settleSettings();
            TestFileStore.failWrites = false;
            compare(part("motionRecipeName").text, "작성 중인 이름");
            compare(config.motionBase, "fluent");
            verify(config.settingsMessage.length > 0);
        }
        function test_recipe_load_queued_behind_a_failed_write_keeps_the_name_until_retried() {
            config.applyStyle("apple");
            config.saveMotionRecipe("다시 불러올 조합");
            settleSettings();
            config.applyStyle("fluent");
            settleSettings();
            part("motionRecipeName").text = "이전 이름";
            TestFileStore.deferWrites = true;
            config.applyDessert("jelly");
            tryVerify(() => TestFileStore.pending.length === 1);
            studio.loadRecipe(0);
            TestFileStore.failWrites = true;
            TestFileStore.finishOne();
            TestFileStore.failWrites = false;
            TestFileStore.deferWrites = false;
            settleSettings();
            // The load was composed over the failed write and is discarded with it.
            compare(config.motionBase, "fluent");
            compare(part("motionRecipeName").text, "이전 이름");
            studio.loadRecipe(0);
            settleSettings();
            compare(config.motionBase, "apple");
            compare(part("motionRecipeName").text, "다시 불러올 조합");
        }

        function test_history_buttons_restore_motion_without_touching_the_library_or_accessibility() {
            config.saveMotionRecipe("보관한 기본 조합");
            config.setOption("reducedMotion", true);
            settleSettings();
            compare(part("motionUndo").enabled, false);
            tap("motionBase-apple");
            tap("motionDessert-pudding");
            verify(part("motionUndo").enabled);
            tap("motionUndo");
            compare(config.motionBase, "apple");
            compare(config.motionDessert, "marshmallow");
            compare(config.reducedMotion, true);
            compare(config.motionRecipes.length, 1);
            verify(part("motionRedo").enabled);
            tap("motionRedo");
            compare(config.motionDessert, "pudding");
            compare(config.reducedMotion, true);
            compare(config.motionRecipes.length, 1);
        }
        function test_four_recipe_limit_preserves_existing_recipes() {
            for (let i = 0; i < 4; ++i) config.saveMotionRecipe("레시피 " + i);
            part("motionRecipeName").text = "다섯 번째";
            tap("motionSaveRecipe");
            compare(config.motionRecipes.length, 4);
            compare(config.motionRecipes[0].name, "레시피 0");
            verify(config.settingsMessage.length > 0);
        }
        function test_reset_preserves_colour_accessibility_and_saved_recipes() {
            config.setOption("flavour", "Mint");
            config.setOption("reducedMotion", true);
            config.setOption("animationsEnabled", false);
            config.applyStyle("apple");
            config.applyDessert("caramel");
            config.saveMotionRecipe("보관할 조합");
            config.setMotionOption("speed", 1.5);
            tap("motionResetAll");
            compare(config.motionBase, "house");
            compare(config.motionDessert, "marshmallow");
            compare(config.motionCustomized, false);
            compare(config.flavour, "Mint");
            compare(config.reducedMotion, true);
            compare(config.animationsEnabled, false);
            compare(config.motionRecipes.length, 1);
        }
        function test_exit_preview_is_directional_monotone_and_uses_exit_time() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            preview.gestureScenario = "exit";
            waitForRendering(studio);
            verify(part("motionGestureScenarios").visible);
            const sample = part("motionGesturePreview");
            sample.replay(0);
            verify(sample.trace && sample.trace.target > 0);
            compare(sample.trace.overshoot, 0);
            let previous = sample.trace.values[0];
            for (const value of sample.trace.values) {
                verify(value >= previous - 0.0001);
                previous = value;
            }
            const originalTime = sample.trace.duration;
            tryCompare(preview, "playing", false, 2500);
            compare(sample.offset, sample.limit);
            config.setMotionOption("gestureExitFactor", 1.5);
            settleSettings();
            sample.replay(0);
            verify(sample.trace.duration > originalTime);
            preview.gestureScenario = "settle";
            compare(sample.offset, 0);
            compare(preview.playing, false);
            sample.replay(0);
            compare(sample.trace.target, 0);
        }
        function test_gesture_channel_preview_uses_selected_channel() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            waitForRendering(studio);
            verify(part("motionGestureChannels").visible);
            const style = part("motionPreviewStyle");
            const sample = part("motionGesturePreview");
            compare(style.channel, "sheet");
            config.setMotionOption("notificationsGestureSpring", 0);
            config.setMotionOption("notificationsGestureResistance", 2);
            settleSettings();
            preview.gestureChannel = "notifications";
            compare(style.channel, "notifications");
            compare(style.resolved.gestureSpring, 0);
            compare(style.resolved.gestureResistance, 0.8);
            sample.replay(0);
            verify(sample.trace !== null);
            compare(sample.trace.overshoot, 0);
            preview.gestureChannel = "dock";
            compare(style.channel, "dock");
            compare(style.resolved.gestureSpring, 1);
            compare(sample.offset, 0);
            compare(preview.playing, false);
        }
        function test_gesture_preview_replays_and_respects_reduced_motion() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            waitForRendering(studio);
            const sample = part("motionGesturePreview");
            preview.replay();
            verify(sample.offset > 0 && preview.playing);
            verify(sample.trace && sample.trace.duration > 0);
            compare(sample.trace.values.length, 97);
            compare(sample.trace.velocities.length, 97);
            verify(part("motionCurveModes").visible);
            config.setMotionOption("gestureVelocitySmoothing", 64);
            settleSettings();
            compare(part("motionGestureInput").visualSmoothing, 64);
            preview.replay();
            verify(part("motionCurveInspector").visible);
            tryCompare(preview, "playing", false, 2000);
            compare(sample.offset, 0);
            sample.replay(0);
            const slow = sample.trace.duration;
            sample.replay(-1400);
            verify(sample.trace.duration < slow);
            tryCompare(preview, "playing", false, 2000);
            config.setMotionOption("gestureResistance", 1.7);
            settleSettings();
            compare(config.motionValue("gestureResistance"), 1.7);
            config.setOption("reducedMotion", true);
            settleSettings();
            preview.replay();
            compare(sample.offset, 0);
            compare(preview.playing, false);
        }
        function test_hold_confirmation_setting_survives_motion_disable() {
            config.setOption("animationsEnabled", false);
            settleSettings();
            const slider = part("motion-gestureHoldDuration");
            verify(slider.enabled);
            config.setMotionOption("gestureHoldDuration", 250);
            settleSettings();
            compare(part("motionGestureInput").holdDuration, 250);
            config.setOption("touchGesturesEnabled", false);
            settleSettings();
            compare(slider.enabled, false);
        }
        function test_input_sensitivity_is_available_with_motion_disabled() {
            config.setOption("animationsEnabled", false);
            settleSettings();
            const distance = part("motion-gestureDistanceSensitivity");
            const flick = part("motion-gestureFlickSensitivity");
            verify(distance.enabled && flick.enabled);
            config.setMotionOption("gestureDistanceSensitivity", 1.5);
            config.setMotionOption("gestureFlickSensitivity", 0.75);
            settleSettings();
            const input = part("motionGestureInput");
            compare(input.distanceSensitivity, 1.5);
            compare(input.flickSensitivity, 0.75);
            fuzzyCompare(input.effectiveCommitDistance, input.commitDistance / 1.5, 0.001);
            config.setOption("touchGesturesEnabled", false);
            settleSettings();
            compare(distance.enabled, false);
            compare(flick.enabled, false);
        }
        function test_frame_diagnostics_runs_only_for_opt_in_visible_playback() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            waitForRendering(studio);
            const sample = part("motionGesturePreview");
            sample.playbackRate = 0.25;
            sample.replay(0);
            compare(sample.measuringFrames, false);
            sample.frameDiagnostics = true;
            verify(sample.measuringFrames);
            wait(100);
            sample.seek(0.5);
            compare(sample.measuringFrames, false);
            // CI may use a software renderer; the callback count is not a
            // performance threshold. Verify the bounded collection separately.
            sample.frameIntervals = [];
            for (let i = 0; i < 300; ++i) sample.noteFrame(i + 1);
            compare(sample.frameIntervals.length, 240);
            sample.lastFrameIntervals = sample.frameIntervals.slice();
            sample.targetRefresh = 120;
            compare(sample.frameReport.count, 240);
            sample.replay(0);
            verify(sample.measuringFrames);
            preview.mode = "sheet";
            compare(sample.measuringFrames, false);
        }
        function test_frame_report_export_uses_capture_context_and_clear() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            const sample = part("motionGesturePreview");
            sample.frameDiagnostics = true;
            sample.lastFrameIntervals = [8,9,20,40,8];
            sample.lastFrameContext = {channel:"dock",source:"drag",scenario:"exit",playbackRate:1,
                captureTargetHz:60,display:{width:1280,height:800,dpr:1.25,orientation:"landscape",renderer:"software"}};
            sample.targetRefresh = 120;
            const report = JSON.parse(sample.frameExport);
            compare(report.context.channel, "dock");
            compare(report.statistics.count, 5);
            compare(report.context.captureTargetHz,60);
            compare(report.targetHz,120);
            verify(part("motionFrameDisplayContext").text.includes("DPR 1.25"));
            verify(part("motionFrameBands").visible);
            const scroll = part("motionPreviewScroll");
            function clickVisible(name) {
                const button = part(name);
                waitForRendering(studio);
                const point = button.mapToItem(scroll.contentItem,0,0);
                scroll.contentY = Math.max(0,Math.min(scroll.contentHeight-scroll.height,point.y-12));
                wait(30);
                mouseClick(button);
            }
            clickVisible("motionFrameExportToggle");
            verify(part("motionFrameExportText").readOnly);
            compare(JSON.parse(part("motionFrameExportText").text).context.source, "drag");
            clickVisible("motionFrameClear");
            compare(sample.frameReport.count, 0);
            compare(sample.frameExport, "");
            sample.frameDisplayInvalidated=true;
            sample.clearFrameReport();
            compare(sample.frameDisplayInvalidated,false);
        }
        function test_curve_comparison_preserves_baseline_across_recipe_changes() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            waitForRendering(studio);
            const sample = part("motionGesturePreview");
            const inspector = part("motionCurveInspector");
            sample.replay(0);
            inspector.pinBaseline();
            const baseline = inspector.comparisonTrace;
            verify(baseline !== null && inspector.comparable);
            config.setMotionOption("gestureSettleFactor", 1.6);
            settleSettings();
            compare(inspector.comparisonTrace, baseline);
            sample.replay(0);
            verify(inspector.trace.duration > baseline.duration);
            verify(part("motionComparisonMetrics").visible);
            inspector.plotMode = "acceleration";
            preview.gestureChannel = "dock";
            compare(inspector.comparable, false);
            preview.gestureChannel = "sheet";
            compare(inspector.comparable, true);
            inspector.clearBaseline();
            compare(inspector.comparisonTrace, null);
        }
        function test_velocity_shape_follows_model_time_and_resets() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            config.setMotionOption("gestureVelocityDeformation", 1);
            config.setMotionOption("gestureDeformation", 0);
            settleSettings();
            const sample = part("motionGesturePreview");
            sample.replay(1200);
            sample.seek(0.15);
            verify(Math.abs(sample.modelVelocity) > 0);
            verify(sample.shape.along > 1 && sample.shape.along <= 1.1);
            fuzzyCompare(sample.shape.along * sample.shape.cross, 1, 1e-9);
            sample.seek(1);
            compare(sample.shape.along, 1);
            compare(sample.shape.cross, 1);
        }
        function test_mechanical_shape_preview_is_opt_in_and_accessible() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            config.setMotionOption("gestureSpringModel", "mechanical");
            config.setMotionOption("gestureDeformation", 1);
            settleSettings();
            const sample = part("motionGesturePreview");
            sample.replay(0);
            sample.seek(0);
            verify(sample.shape.along > 1 && sample.shape.cross < 1);
            config.setOption("reducedMotion", true);
            settleSettings();
            sample.replay(0);
            compare(sample.shape.along, 1);
            compare(sample.shape.cross, 1);
        }
        function test_timeline_seek_slow_motion_and_accessibility() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            waitForRendering(studio);
            const sample = part("motionGesturePreview");
            verify(part("motionTimeline").visible);
            verify(part("motionPlaybackRates").visible);
            sample.playbackRate = 0.25;
            sample.replay(0);
            verify(sample.running && sample.trace.duration > 0);
            const duration = sample.trace.duration;
            sample.seek(0.5);
            compare(sample.running, false);
            compare(sample.playhead, 0.5);
            fuzzyCompare(sample.modelTime, duration / 2, 0.01);
            fuzzyCompare(sample.offset, Recipes.samplePlan(sample.lastPlan, duration / 2), 0.01);
            sample.seek(1);
            compare(sample.offset, 0);
            config.setOption("reducedMotion", true);
            settleSettings();
            sample.replay(0);
            compare(sample.running, false);
            sample.seek(0.2);
            compare(sample.offset, 0);
        }
        function test_collision_preview_uses_bounded_trajectory() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            preview.gestureKind = "swipe";
            config.setMotionOption("gestureCollision", 0.8);
            config.setMotionOption("gestureSpringModel", "mechanical");
            config.setMotionOption("gestureDampingRatio", 0.2);
            settleSettings();
            const sample = part("motionGesturePreview");
            sample.replay(2000);
            verify(sample.lastPlan.collisions !== undefined);
            for (const t of [0,0.1,0.2,0.3,0.5,0.8,1]) {
                sample.seek(t);
                verify(Math.abs(sample.offset) <= sample.limit + 0.001);
            }
            compare(sample.offset, 0);
        }
        function test_liquid_shader_has_safe_software_fallback() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            preview.gestureKind = "swipe";
            config.setMotionOption("liquidBridge", 1);
            settleSettings();
            const sample = part("motionGesturePreview");
            const loader = part("motionLiquidShader");
            sample.replay(0);
            sample.seek(0);
            verify(Math.abs(sample.offset) > 0);
            compare(sample.gpuLiquidAvailable, false);
            compare(loader.active, false);
            compare(loader.item, null);
            config.setMotionOption("motionQuality", "economy");
            settleSettings();
            compare(sample.style.resolved.liquidBridge, 0);
        }
        function test_glass_refraction_does_not_allocate_in_software_or_economy() {
            const preview=part("motionPreview");
            preview.mode="gesture";
            preview.gestureKind="swipe";
            config.setMotionOption("glassRefraction",1);
            settleSettings();
            const sample=part("motionGesturePreview");
            const backdrop=part("motionGlassBackdrop"), lens=part("motionGlassShader");
            compare(sample.gpuGlassAvailable,false);
            compare(sample.glassEnabled,false);
            compare(backdrop.active,false);
            compare(backdrop.item,null);
            compare(lens.active,false);
            compare(lens.item,null);
            config.setMotionOption("motionQuality","economy");
            settleSettings();
            compare(sample.style.resolved.glassRefraction,0);
            compare(lens.item,null);
        }
        function test_motion_blur_shader_has_safe_software_and_seek_fallback() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            preview.gestureKind = "swipe";
            config.setMotionOption("motionBlur", 1);
            settleSettings();
            const sample = part("motionGesturePreview");
            const loader = part("motionBlurShader");
            sample.replay(2000);
            compare(sample.gpuBlurAvailable, false);
            compare(loader.active, false);
            compare(loader.item, null);
            sample.seek(0.5);
            compare(sample.blurDistance, 0);
            config.setOption("reducedMotion", true);
            settleSettings();
            compare(sample.style.resolved.motionBlur, 0);
            compare(loader.active, false);
        }
        function test_local_sensitivity_is_editable_without_spatial_motion() {
            config.setOption("reducedMotion",true);
            config.setMotionOption("sheetThreeSensitivity",0.75);
            settleSettings();
            const preview=part("motionPreview");
            preview.mode="gesture"; preview.gestureKind="local";
            const stage=part("motionLocalGesturePractice");
            stage.kind="three";
            show(stage);
            compare(stage.sensitivity,0.75);
            fuzzyCompare(stage.distanceDetent,40/0.75,0.000001);
            verify(part("motion-sheetThreeSensitivity").enabled);
            stage.simulate();
            compare(stage.result,1);
            config.setMotionOption("sheetThreeSensitivity",1.5);
            settleSettings();
            fuzzyCompare(stage.distanceDetent,40/1.5,0.000001);
            stage.simulate();
            compare(stage.result,1);
        }
        function test_local_gesture_practice_uses_real_release_policy_without_actions() {
            const preview=part("motionPreview");
            preview.mode="gesture";
            preview.gestureKind="local";
            waitForRendering(studio);
            const stage=part("motionLocalGesturePractice");
            show(stage);
            verify(stage.visible && !part("motionGestureInput").visible);
            stage.kind="three";
            const x=stage.width/2-25,y=stage.height/2;
            const touch=touchEvent(stage);
            touch.press(0,stage,x-24,y).press(1,stage,x+24,y).press(2,stage,x,y+24).commit();
            touch.move(0,stage,x+26,y).move(1,stage,x+74,y).move(2,stage,x+50,y+24).commit();
            tryCompare(stage,"candidate",1);
            compare(stage.completed,0);
            touch.release(0,stage,x+26,y).stationary(1).stationary(2).commit();
            compare(stage.completed,0);
            touch.release(1,stage,x+74,y).release(2,stage,x+50,y+24).commit();
            tryCompare(stage,"completed",1);
            compare(stage.result,1);
            stage.kind="pair";
            stage.simulate();
            compare(stage.result,-1);
            compare(stage.completed,2);
            verify(stage.simulated);
            stage.kind="corner";
            config.setMotionOption("sheetCornerAction","close");
            settleSettings();
            stage.simulate();
            compare(stage.result,1);
            compare(stage.completed,3);
            verify(part("motionLocalGestureFeedback").text.includes("패널 닫기"));
            compare(preview.mode,"gesture");
            config.setOption("reducedMotion",true);
            settleSettings();
            stage.simulate();
            compare(stage.completed,4);
            preview.gestureKind="swipe";
            compare(stage.visible,false);
            verify(part("motionGestureInput").visible);
        }
        function test_two_finger_preview_returns_on_shared_clock() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            preview.gestureKind = "pinch";
            waitForRendering(studio);
            const stage = part("motionPinchPreview");
            show(stage);
            verify(stage.visible && !part("motionGestureInput").visible);
            const x = stage.width / 2, y = stage.height / 2;
            const touch = touchEvent(stage);
            touch.press(0, stage, x - 25, y).press(1, stage, x + 25, y).commit();
            touch.move(0, stage, x - 45, y - 10).move(1, stage, x + 45, y + 10).commit();
            wait(30);
            touch.move(0, stage, x - 58, y - 14).move(1, stage, x + 58, y + 14).commit();
            tryCompare(stage, "pinching", true);
            // PinchHandler defines its scale origin when the grab becomes
            // active, not at the first press. Test a post-grab sample.
            touch.move(0, stage, x - 76, y - 18).move(1, stage, x + 76, y + 18).commit();
            tryVerify(() => stage.scaleFactor > 1.01 && stage.scaleFactor <= 1.450001, 1000,
                "scale after grab: " + stage.scaleFactor);
            touch.release(0, stage, x - 76, y - 18).release(1, stage, x + 76, y + 18).commit();
            tryCompare(stage, "returning", false, 2000);
            compare(stage.pose, [0,0,0,0]);
            config.setOption("reducedMotion", true);
            settleSettings();
            stage.replay();
            compare(stage.pose, [0,0,0,0]);
            preview.gestureKind = "swipe";
            compare(stage.visible, false);
            compare(part("motionGestureInput").visible, true);
        }
        function test_two_finger_elastic_preview_keeps_pose_bounds() {
            config.setMotionOption("pinchRebound", 1);
            config.setMotionOption("gestureRotationSpring", 2);
            settleSettings();
            const preview = part("motionPreview");
            preview.mode = "gesture";
            preview.gestureKind = "pinch";
            waitForRendering(studio);
            const stage = part("motionPinchPreview");
            show(stage);
            stage.replay();
            verify(stage.returning);
            for (let i = 0; i < 20 && stage.returning; ++i) {
                verify(Math.abs(stage.pose[0]) <= stage.limitX + 0.000001);
                verify(Math.abs(stage.pose[1]) <= stage.limitY + 0.000001);
                verify(stage.scaleFactor >= 0.649999 && stage.scaleFactor <= 1.450001);
                verify(Math.abs(stage.pose[3]) <= 32.000001);
                wait(20);
            }
            tryCompare(stage, "returning", false, 2000);
            compare(stage.pose, [0,0,0,0]);
        }
        function test_gesture_preview_real_touch_records_release_without_shell_action() {
            const preview = part("motionPreview");
            preview.mode = "gesture";
            waitForRendering(studio);
            const input = part("motionGestureInput");
            const sample = part("motionGesturePreview");
            verify(input.visible);
            const x = input.width / 2, y = input.height / 2;
            const touch = touchEvent(input);
            touch.press(0, input, x, y).commit();
            wait(20);
            touch.move(0, input, x + 30, y).commit();
            wait(20);
            touch.move(0, input, x + 78, y).commit();
            wait(20);
            verify(input.active && sample.offset > 0);
            wait(180);
            touch.release(0, input, x + 78, y).commit();
            verify(sample.trace !== null);
            compare(sample.lastVelocity, 0, "held release has no stale momentum");
            compare(sample.trace.values[96], 0);
            verify(sample.recorded && sample.recorded.samples.length > 1);
            verify(sample.recorded.duration <= 8000);
            tryCompare(sample, "offset", 0, 2000);
            const captured = sample.recorded;
            config.setMotionOption("gestureResistance", 1.5);
            settleSettings();
            compare(sample.recorded, captured, "recipe edits retain only the local input record");
            sample.playbackRate = 2;
            sample.replayRecorded();
            verify(sample.replayingInput);
            tryCompare(sample, "replayingInput", false, 2000);
            tryCompare(sample, "running", false, 2000);
            compare(sample.offset, 0);
            sample.clearRecording();
            compare(sample.recorded, null);
            config.setOption("reducedMotion", true);
            settleSettings();
            const next = touchEvent(input);
            next.press(0, input, x, y).commit();
            wait(20);
            next.move(0, input, x + 32, y).commit();
            wait(20);
            next.move(0, input, x + 78, y).commit();
            wait(20);
            verify(input.active);
            compare(sample.offset, 0);
            next.release(0, input, x + 78, y).commit();
            compare(sample.offset, 0);
        }
        function test_preview_is_finite_and_obeys_motion_disable() {
            const preview = part("motionPreview");
            preview.mode = "press";
            preview.replay();
            compare(preview.demoPressed, true);
            tryCompare(preview, "demoPressed", false, 2000);
            preview.mode = "sheet";
            preview.togglePanel();
            tryCompare(preview, "reveal", 0, 2000);
            preview.replay();
            verify(preview.playing);
            config.setOption("animationsEnabled", false);
            settleSettings();
            compare(preview.playing, false);
            compare(preview.reveal, 1);
        }
        function test_preview_uses_reduced_motion_pose() {
            config.setMotionOption("entryStyle", "slide");
            config.setOption("reducedMotion", true);
            settleSettings();
            const preview = part("motionPreview");
            preview.replay();
            wait(30);
            const sample = part("motionAnimatedSample");
            compare(sample.scale, 1);
            compare(sample.transform[0].x, 0);
            compare(sample.transform[0].y, 0);
        }
        function test_spring_preview_has_independent_monotonic_opacity() {
            config.applyDessert("jelly");
            config.setMotionOption("curve", "spring");
            config.setMotionOption("elasticity", 2);
            config.setMotionOption("damping", 0);
            config.setMotionOption("speed", 0.5);
            config.setMotionOption("sheetFactor", 2);
            settleSettings();
            const preview = part("motionPreview");
            const style = part("motionPreviewStyle");
            const sample = part("motionAnimatedSample");
            verify(style.duration("enter") > style.duration("fade") + 50);
            preview.replay();
            let previous = preview.fadeAmount;
            compare(findChild(preview, "motionRevealAnimation").easing.type, style.easing("enter"));
            let overshot = false;
            let independent = false;
            for (let i = 0; i < 120 && preview.playing; ++i) {
                wait(16);
                verify(preview.fadeAmount >= previous - 0.0001, "the fade never reverses with the spring");
                verify(preview.fadeAmount >= 0 && preview.fadeAmount <= 1);
                compare(sample.opacity, preview.fadeAmount);
                previous = preview.fadeAmount;
                overshot = overshot || preview.reveal > 1.001;
                independent = independent || (preview.fadeAmount === 1 && Math.abs(preview.reveal - 1) > 0.01);
            }
            compare(preview.playing, false);
            compare(preview.fadeAmount, 1);
            verify(overshot, "the selected geometry really uses a spring");
            verify(independent, "opacity settles while the geometry is still moving");
        }
        function test_preview_uses_production_momentum_driver_for_both_surfaces() {
            config.setMotionOption("transitionMomentum", 1);
            config.setMotionOption("speed", 0.5);
            config.setMotionOption("dockFactor", 2);
            config.setMotionOption("sheetFactor", 2);
            config.setMotionOption("entryStyle", "slide");
            config.setMotionOption("exitStyle", "sink");
            config.setMotionOption("curve", "spring");
            settleSettings();
            const preview = part("motionPreview");
            const pose = part("motionPreviewPoseDriver");
            for (const mode of ["dock", "sheet"]) {
                preview.mode = mode;
                preview.reset(true);
                preview.togglePanel();
                tryVerify(() => pose.ordinaryPhase > 0.01 && pose.ordinaryPhase < 0.9, 1000);
                const before = [preview.reveal, preview.poseX, preview.poseY, preview.poseScale];
                preview.togglePanel();
                compare([preview.reveal, preview.poseX, preview.poseY, preview.poseScale], before);
                verify(preview.kineticActive);
                tryCompare(preview, "playing", false, 2500);
                compare([preview.reveal, preview.poseX, preview.poseY, preview.poseScale], [1, 0, 0, 1]);
            }
            preview.togglePanel();
            config.setOption("reducedMotion", true);
            settleSettings();
            compare(preview.playing, false);
            compare(preview.reveal, 0);
        }
        function test_preview_setting_change_preserves_closed_target() {
            const preview = part("motionPreview");
            preview.togglePanel();
            verify(preview.playing);
            config.setOption("reducedMotion", true);
            settleSettings();
            compare(preview.open, false);
            compare(preview.reveal, 0);
            compare(preview.fadeAmount, part("motionPreviewStyle").exitOpacity);
            compare(preview.playing, false);
            compare(part("motionAnimatedSample").visible, false);
        }
        function test_preview_reversal_preserves_the_current_pose_and_opacity() {
            config.setMotionOption("speed", 0.5);
            config.setMotionOption("sheetFactor", 2);
            config.setMotionOption("motionDistance", 36);
            config.setMotionOption("entryStyle", "slide");
            config.setMotionOption("exitStyle", "sink");
            settleSettings();
            const preview = part("motionPreview");
            preview.replay();
            wait(90);
            verify(preview.poseX > 0);
            const entering = [preview.poseX, preview.poseY, preview.poseScale, preview.fadeAmount];
            preview.togglePanel();
            compare([preview.poseX, preview.poseY, preview.poseScale, preview.fadeAmount], entering);
            wait(70);
            verify(preview.poseY > 0);
            const exiting = [preview.poseX, preview.poseY, preview.poseScale, preview.fadeAmount];
            preview.togglePanel();
            compare([preview.poseX, preview.poseY, preview.poseScale, preview.fadeAmount], exiting);
            tryCompare(preview, "playing", false, 2000);
            compare(preview.poseX, 0);
            compare(preview.poseY, 0);
            compare(preview.poseScale, 1);
            compare(preview.fadeAmount, 1);
            preview.togglePanel();
            tryCompare(preview, "playing", false, 2000);
            const style = part("motionPreviewStyle");
            compare(preview.poseX, style.exitX);
            compare(preview.poseY, style.exitY);
            compare(preview.poseScale, style.exitScale);
            compare(preview.fadeAmount, style.exitOpacity);
            compare(part("motionAnimatedSample").visible, false);
        }
        function test_wide_preview_stays_visible_while_adjustments_scroll() {
            verify(studio.wideLayout);
            const preview = part("motionPreview");
            const before = preview.mapToItem(studio, 0, 0);
            show(part("motion-motionDistance"));
            verify(part("motionSettingsScroll").contentY > 0);
            compare(preview.mapToItem(studio, 0, 0), before);
            verify(preview.visible);
            verify(before.x + preview.width <= part("motionSettingsScroll").x);
        }
        function test_compact_preview_is_created_only_when_opened_and_retained() {
            root.width = 320;
            root.height = 400;
            const fresh = createTemporaryObject(studioComponent, root, {theme: config});
            verify(fresh !== null);
            compare(fresh.wideLayout, false);
            const loader = findChild(fresh, "motionPreviewLoader");
            verify(loader !== null);
            compare(loader.active, false);
            compare(loader.item, null);
            compare(findChild(fresh, "motionPreview"), null);
            fresh.showPreview();
            tryVerify(() => loader.item !== null);
            const sample = loader.item;
            compare(sample.objectName, "motionPreview");
            sample.mode = "press";
            fresh.returnToAdjustments();
            compare(loader.item, sample);
            compare(sample.visible, false);
            fresh.showPreview();
            compare(loader.item, sample);
            compare(sample.mode, "press");
            tryCompare(sample, "visible", true);
        }

        function test_fresh_wide_layout_loads_preview_without_a_request() {
            const loader = findChild(studio, "motionPreviewLoader");
            verify(loader !== null);
            compare(studio.wideLayout, true);
            verify(loader.active);
            tryVerify(() => loader.item !== null);
            compare(loader.item.objectName, "motionPreview");
        }

        function test_compact_preview_returns_to_the_exact_adjustment_position() {
            root.width = 272;
            root.height = 300;
            waitForRendering(studio);
            show(part("motion-elasticity"));
            const scroll = part("motionSettingsScroll");
            const before = scroll.contentY;
            verify(before > 0);
            tap("motionPreviewSwitch");
            verify(studio.compactPreviewOpen);
            compare(scroll.visible, false);
            verify(part("motionPreview").visible);
            verify(part("motionPreview").playing, "opening the preview starts one finite sample");
            verify(part("motionHistoryBar").height <= 56);
            tap("motionPreviewSwitch");
            compare(studio.compactPreviewOpen, false);
            compare(scroll.visible, true);
            compare(part("motionPreview").playing, false, "hidden previews stop immediately");
            tryCompare(scroll, "contentY", before);
            verify(part("motionHistoryBar").y >= 240);
        }
        function test_compact_width_keeps_cards_and_sliders_inside_and_touchable() {
            // A 320px screen leaves 272px after the surrounding sheet's insets.
            root.width = 272;
            root.height = 360;
            waitForRendering(studio);
            for (const entry of Recipes.bases.concat(Recipes.desserts)) {
                const prefix = Recipes.bases.some(base => base.id === entry.id) ? "motionBase-" : "motionDessert-";
                const card = part(prefix + entry.id);
                const point = card.mapToItem(studio, 0, 0);
                verify(card.width >= 48 && card.height >= 48);
                verify(point.x >= 0 && point.x + card.width <= studio.width + 1);
            }
            for (const mode of ["auto", "custom", "keyframes", "timeline"]) {
                config.setMotionOption("curve", mode);
                if (mode === "timeline") config.setMotionOption("timelineCount",6);
                settleSettings();
                waitForRendering(studio);
                for (const entry of Recipes.controls) {
                    if (entry.group === "사용자 곡선" && mode !== "custom") continue;
                    if (entry.group === "키프레임" && mode !== "keyframes") continue;
                    if (entry.group === "다중 키프레임" && mode !== "timeline") continue;
                    if (["가로 이동 트랙","세로 이동 트랙","크기 트랙","회전 트랙","불투명도 트랙"].includes(entry.group)) continue;
                    const slider = part("motion-" + entry.key);
                    const point = slider.mapToItem(studio, 0, 0);
                    verify(slider.visible, entry.key + " visible in " + mode);
                    verify(slider.width >= 48 && slider.height >= 48, entry.key + " touch target");
                    verify(point.x >= 0 && point.x + slider.width <= studio.width + 1, entry.key + " fits");
                }
            }
            const editor=part("motionCustomCurveEditor");
            for (const [axis,key,group] of [["x","X","가로 이동 트랙"],["y","Y","세로 이동 트랙"],["scale","Scale","크기 트랙"],["rotation","Rotation","회전 트랙"],["opacity","Opacity","불투명도 트랙"]]) {
                editor.trackAxis=axis;
                config.setMotionTimeline(editor.points,axis);
                settleSettings();
                waitForRendering(studio);
                verify(editor.independent);
                config.setMotionTimelineTiming(axis,true);
                settleSettings();
                waitForRendering(studio);
                verify(editor.detached);
                for (const entry of Recipes.controls.filter(e=>e.group===group)) {
                    const slider=part("motion-"+entry.key), p=slider.mapToItem(studio,0,0);
                    verify(slider.visible && slider.width>=48 && slider.height>=48,entry.key);
                    verify(p.x>=0 && p.x+slider.width<=studio.width+1,entry.key+" fits");
                }
            }
            const scroll = part("motionSettingsScroll");
            verify(scroll.contentHeight > scroll.height);
        }
    }
}
