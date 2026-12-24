import QtQuick
import QtTest
import "../../companion-shell" as Shell

TestCase {
    id: test
    name: "SettingsIntegration"
    when: windowShown
    width: 400
    height: 400
    Shell.Config { id: config }
    Shell.ThemePreview { id: preview; visible: false; width: 300; theme: config; values: config.editingOptions }
    Shell.ThemeStudio { id: studio; visible: false; width: 760; theme: config; mode: "mix" }
    SignalSpy { id: saved; target: config; signalName: "optionsSaved" }
    SignalSpy { id: failed; target: config; signalName: "optionsSaveFailed" }
    readonly property var store: findChild(config, "settingsStore")
    function init() {
        config.pendingOptions = null;
        config.queuedOptions = null;
        config.pendingUndoGeneration = 0;
        config.queuedUndoGeneration = 0;
        // Reset through the current history owner; themeUndoOptions is a
        // read-only projection, not the transaction's storage.
        config.clearThemeUndo();
        config.themeUndoGeneration = 0;
        verify(config.themeUndoOptions === null && config.durableThemeUndoRecord === null
            && config.pendingThemeUndoRecord === null && config.queuedThemeUndoRecord === null);
        config.settingsWritable = true;
        config.applyOptions(config.normalized({}));
        store.writeCount = 0;
        store.persistedText = "";
        saved.clear();
        failed.clear();
    }
    function flush() {
        for (let i = 0; i < 8 && config.optionsSaving; i++) {
            if (config.pendingOptions) store.finishSave();
            wait(0);
        }
        compare(config.optionsSaving, false);
    }
    function test_saved_app_popup_choices_load_and_older_files_load_without_them() {
        verify(config.loadSettings(JSON.stringify({schemaVersion: 5,
            notificationMutedApps: [" 메일   앱 ", "메일 앱", 7, "bad\u0000name", "메신저"]}), "loaded"));
        compare(config.notificationMutedApps, ["메일 앱", "메신저"]);
        compare(config.editingOptions.notificationMutedApps, ["메일 앱", "메신저"]);
        compare(store.writeCount, 0, "loading never rewrites the settings file");
        verify(config.loadSettings(JSON.stringify({schemaVersion: 5, flavour: "Mint"}), "loaded"));
        compare(config.notificationMutedApps, []);
        compare(config.editingOptions.notificationMutedApps, []);
        compare(store.writeCount, 0);
        verify(config.loadSettings("{}", "loaded"));
    }
    function test_notification_retention_and_lock_privacy_load_with_safe_defaults() {
        verify(config.loadSettings(JSON.stringify({schemaVersion: 5, notificationRetentionMinutes: 10080,
            notificationLockPrivacy: false}), "loaded"));
        compare(config.notificationRetentionMinutes, 10080);
        compare(config.notificationLockPrivacy, false);
        verify(config.loadSettings(JSON.stringify({schemaVersion: 5, notificationRetentionMinutes: 99,
            notificationLockPrivacy: "no"}), "loaded"));
        compare(config.notificationRetentionMinutes, 0, "unknown periods keep the session-only history");
        compare(config.notificationLockPrivacy, true, "content stays hidden unless explicitly turned off");
        verify(config.loadSettings(JSON.stringify({schemaVersion: 5, flavour: "Mint"}), "loaded"));
        compare(config.notificationRetentionMinutes, 0);
        compare(config.notificationLockPrivacy, true);
        compare(store.writeCount, 0, "loading never rewrites the settings file");
        verify(config.loadSettings("{}", "loaded"));
    }
    function test_legacy_aliases_share_one_queued_contract() {
        config.setOptions({accentMode: "custom", customAccent: "#3978ba", surfaceRadius: 8,
            tasks: [{id: "private", text: "남겨 둘 할 일", done: true}], touchGesturesEnabled: false});
        compare(config.editingOptions.colorMode, "accent");
        compare(config.editingOptions.surfaceRoundness, 8);
        config.setOptions({customColorsEnabled: true, customTint: "#DDB0EA", surfaceRoundness: 36});
        compare(config.editingOptions.colorMode, "custom");
        compare(config.editingOptions.surfaceRadius, 36);
        compare(config.colorMode, "palette", "live colours wait for successful persistence");
        store.finishSave();
        compare(config.colorMode, "accent");
        compare(config.surfaceRadius, 8);
        compare(saved.count, 1);
        flush();
        compare(config.colorMode, "custom");
        compare(config.surfaceRadius, 36);
        compare(config.surfaceRoundness, 36);
        compare(config.touchGesturesEnabled, false);
        compare(config.tasks[0].text, "남겨 둘 할 일");
        const disk = JSON.parse(store.persistedText);
        compare(disk.schemaVersion, 5);
        compare(disk.colorMode, "custom");
        compare(disk.accentMode, "custom");
        compare(disk.customColorsEnabled, true);
        compare(disk.tasks[0].done, true);
    }
    function test_failure_signals_and_retry_do_not_publish_unsaved_colours() {
        config.setOptions({accentMode: "custom", customAccent: "#3978BA"});
        flush();
        const before = String(config.paper);
        saved.clear();
        config.applyThemeRecipe("grape-jelly");
        verify(config.canUndoTheme);
        config.setOption("surfaceRadius", 10);
        store.failSave();
        compare(failed.count, 1);
        compare(saved.count, 0);
        compare(config.colorMode, "accent");
        compare(String(config.paper), before);
        verify(config.canUndoTheme, "a failed write keeps recovery history");
        config.applyThemeRecipe("grape-jelly");
        flush();
        compare(config.colorMode, "custom");
        compare(saved.count, 1);
        verify(config.undoThemeChange());
        flush();
        compare(config.colorMode, "accent");
        compare(String(config.paper), before);
    }
    function test_unrelated_edits_and_completions_keep_task_model_identity() {
        config.setOption("tasks", [{id: "one", text: "초점을 유지할 할 일", done: false}]);
        const list = config.editingOptions.tasks;
        config.setOption("touchGesturesEnabled", false);
        verify(config.editingOptions.tasks === list, "an unrelated edit keeps the focused list");
        store.finishSave();
        verify(config.editingOptions.tasks === list);
        flush();
        verify(config.editingOptions.tasks === list);
        verify(config.tasks === list);
        const copy = config.currentOptions();
        copy.surfaceMaterials.panel = "glass";
        copy.effectLayers.push("foil");
        compare(config.surfaceMaterials.panel, "inherit", "mutable appearance values remain deep copies");
        compare(config.effectLayers.length, 0);
    }
    function test_new_recipe_history_survives_older_undo_completion() {
        config.applyThemeRecipe("custard-pudding");
        flush();
        verify(config.undoThemeChange());
        config.applyThemeRecipe("grape-jelly");
        const generation = config.themeUndoGeneration;
        store.finishSave();
        compare(config.themeUndoGeneration, generation);
        verify(config.canUndoTheme);
        flush();
        compare(config.material, "jelly");
        verify(config.canUndoTheme);
        config.setOption("tasks", [{id: "new", text: "복원 뒤에도 남는 메모", done: false}]);
        flush();
        verify(config.undoThemeChange());
        flush();
        compare(config.tasks[0].text, "복원 뒤에도 남는 메모");
        compare(config.canUndoTheme, false);
    }
    function test_equivalent_idle_alias_update_does_not_write_again() {
        verify(config.setOption("surfaceRadius", 24));
        verify(config.setOption("colorMode", "palette"));
        verify(config.setOption("touchGesturesEnabled", true));
        compare(store.writeCount, 0);
        compare(config.optionsSaving, false);
    }
    function test_failed_write_restores_the_pending_preview_and_live_palette() {
        config.setOptions({colorMode: "accent", customAccent: "#3978BA"});
        flush();
        const before = String(config.paper);
        config.applyThemeRecipe("grape-jelly");
        compare(preview.sampleTheme.colorMode, "custom", "preview shows the requested recipe first");
        compare(config.colorMode, "accent", "the live shell keeps the saved choice");
        verify(String(preview.sampleTheme.paper) !== before);
        store.failSave();
        compare(config.editingOptions.colorMode, "accent");
        compare(preview.sampleTheme.colorMode, "accent");
        compare(String(preview.sampleTheme.paper), before);
        compare(String(config.paper), before);
        compare(String(preview.sampleTheme.berry), String(config.berry));
    }
    function test_accent_and_material_editors_share_colours_and_roundness() {
        config.applyThemeRecipe("grape-jelly");
        flush();
        const tint = config.customTint;
        const studioAccent = findChild(studio, "customAccentField");
        const studioTint = findChild(studio, "customTintField");
        studio.colorComparisonOpen = true;
        wait(0);
        const accentPreview = findChild(studio, "themeLightColorPreview");
        verify(studio.chooseAccent("#22AA77"));
        compare(config.editingOptions.colorMode, "custom", "editing a recipe's accent keeps its background mode");
        compare(config.editingOptions.customTint, tint);
        compare(studioAccent.text, "#22AA77");
        flush();
        compare(config.customTint, tint);
        compare(String(accentPreview.resolvedPalette.paper).toLowerCase(), String(config.paper).toLowerCase());
        compare(String(accentPreview.colors.accent), String(config.berry));
        config.setOption("surfaceRadius", 8);
        compare(studio.options.surfaceRoundness, 8);
        compare(config.editingOptions.surfaceRadius, 8);
        flush();
        compare(config.radius, 8);
        studioAccent.text = "#85479B";
        studioTint.text = "#DDB0EA";
        studio.applyColors();
        compare(config.editingOptions.customAccent, "#85479B");
        store.failSave();
        compare(config.customAccent, "#22AA77");
        compare(studioAccent.text, "#22AA77", "failed material writes restore the saved form values");
        compare(config.editingOptions.customTint, tint);
        config.setOption("accentMode", "palette");
        compare(studio.options.customColorsEnabled, false);
        compare(config.editingOptions.accentMode, "palette");
        flush();
        compare(config.colorMode, "palette");
    }
    function test_motion_saves_compose_with_tasks_materials_and_recipe_history() {
        config.setOption("tasks", [{id: "keep", text: "움직임을 바꿔도 보관", done: false}]);
        flush();
        const taskModel = config.tasks;
        config.applyThemeRecipe("grape-jelly");
        config.applyStyle("apple");
        config.applyDessert("mochi");
        config.setMotionOption("motionDistance", 48);
        config.setMotionOption("follow", 1.5);
        config.saveMotionRecipe("새로운 질감");
        compare(config.motionBase, "house", "live motion awaits the durable snapshot");
        compare(config.editingOptions.motionBase, "apple");
        verify(config.editingOptions.tasks === taskModel);
        flush();
        compare(config.motionBase, "apple");
        compare(config.motionDessert, "mochi");
        compare(config.motionDistance, 48);
        compare(config.travel, 48);
        compare(config.motionValue("follow"), 1.5);
        compare(config.motionRecipes.length, 1);
        verify(config.tasks === taskModel);
        verify(config.canUndoTheme, "motion edits retain the preceding appearance undo");
        const copy = config.currentOptions();
        copy.motionOverrides.follow = 0;
        copy.motionRecipes[0].motionOverrides.follow = 0;
        compare(config.motionValue("follow"), 1.5);
        compare(config.motionRecipes[0].motionOverrides.follow, 1.5);
        const savedMotion = JSON.parse(store.persistedText);
        compare(savedMotion.motionDistance, 48);
        compare(savedMotion.motionRecipes[0].motionDessert, "mochi");
        verify(config.undoThemeChange());
        flush();
        compare(config.motionBase, "apple", "appearance-only undo leaves the new motion intact");
        compare(config.motionValue("follow"), 1.5);
        verify(config.tasks === taskModel);
    }
    function test_motion_failure_restores_live_and_editing_values_and_keeps_saved_library() {
        config.applyDessert("jelly");
        config.setMotionOption("elasticity", 1.6);
        config.saveMotionRecipe("보관할 모션");
        flush();
        const recipes = JSON.stringify(config.motionRecipes);
        config.applyStyle("oneui");
        config.setMotionOption("motionDistance", 40);
        config.saveMotionRecipe("저장 실패할 모션");
        compare(config.editingOptions.motionRecipes.length, 2);
        store.failSave();
        compare(config.motionBase, "house");
        compare(config.editingOptions.motionBase, "house");
        compare(config.motionDistance, 12);
        compare(config.editingOptions.motionDistance, 12);
        compare(JSON.stringify(config.motionRecipes), recipes);
        compare(JSON.stringify(config.editingOptions.motionRecipes), recipes);
        verify(config.resetCustomization());
        flush();
        compare(config.motionDessert, "marshmallow");
        compare(config.motionValue("elasticity"), 1);
        compare(JSON.stringify(config.motionRecipes), recipes, "appearance reset keeps the user's named recipes");
    }
}
