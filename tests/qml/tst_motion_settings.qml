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
            config = createTemporaryObject(configComponent, root);
            verify(config !== null);
            config.resetMotion();
            config.setOption("animationsEnabled", true);
            config.setOption("reducedMotion", false);
            config.setOption("fades", true);
            while (config.motionRecipes.length > 0) config.removeMotionRecipe(0);
            studio = createTemporaryObject(studioComponent, root, {theme: config});
            verify(studio !== null);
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
        function show(item) {
            // Saved cards and the customization hint can change the column's
            // height in the same turn. Let its layout settle before scrolling.
            waitForRendering(studio);
            const scroll = part("motionSettingsScroll");
            const point = item.mapToItem(scroll.contentItem, 0, 0);
            scroll.contentY = Math.max(0, Math.min(scroll.contentHeight - scroll.height, point.y - 8));
            wait(30);
        }
        function tap(name) {
            const item = part(name);
            show(item);
            mouseClick(item);
            wait(0);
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
        function test_keyboard_slider_updates_saved_custom_value() {
            const speed = part("motion-speed");
            show(speed);
            speed.forceActiveFocus(Qt.TabFocusReason);
            const before = config.motionValue("speed");
            keyClick(Qt.Key_Right);
            verify(config.motionValue("speed") > before);
            verify(config.motionCustomized);
            compare(speed.value, config.motionValue("speed"));
        }
        function test_keyboard_focus_reveals_an_offscreen_control() {
            root.height = 360;
            const slider = part("motion-ambientFactor");
            const scroll = part("motionSettingsScroll");
            scroll.contentY = 0;
            slider.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => scroll.contentY > 0);
            const point = slider.mapToItem(studio, 0, 0);
            verify(point.y >= 0 && point.y + slider.height <= studio.height);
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
            verify(config.motionValue("motionStrength") > original);
            compare(strength.value, config.motionValue("motionStrength"));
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
            compare(part("motion-motionDistance").enabled, false);
            compare(part("motion-speed").enabled, true);
            compare(config.motionValue("motionDistance"), 32);
            config.setOption("reducedMotion", false);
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
            compare(config.motionRecipes.length, 0);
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
            compare(preview.playing, false);
            compare(preview.reveal, 1);
        }
        function test_preview_uses_reduced_motion_pose() {
            config.setMotionOption("entryStyle", "slide");
            config.setOption("reducedMotion", true);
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
            waitForRendering(studio);
            const preview = part("motionPreview");
            const style = part("motionPreviewStyle");
            const sample = part("motionAnimatedSample");
            verify(style.duration("enter") > style.duration("fade") + 50);
            preview.replay();
            let previous = preview.fadeAmount;
            compare(part("motionPreviewTransition").easing.type, style.easing("enter"));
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
        function test_preview_setting_change_preserves_closed_target() {
            const preview = part("motionPreview");
            preview.togglePanel();
            verify(preview.playing);
            config.setOption("reducedMotion", true);
            compare(preview.open, false);
            compare(preview.reveal, 0);
            compare(preview.fadeAmount, part("motionPreviewStyle").exitOpacity);
            compare(preview.playing, false);
            compare(part("motionAnimatedSample").visible, false);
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
            for (const entry of Recipes.controls) {
                const slider = part("motion-" + entry.key);
                const point = slider.mapToItem(studio, 0, 0);
                verify(slider.width >= 48 && slider.height >= 48);
                verify(point.x >= 0 && point.x + slider.width <= studio.width + 1);
            }
            const scroll = part("motionSettingsScroll");
            verify(scroll.contentHeight > scroll.height);
        }
    }
}
