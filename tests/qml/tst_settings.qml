import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/standalone" as Standalone

TestCase {
    id: test
    name: "SettingsPersistence"
    when: windowShown
    width: 800
    height: 1100
    visible: true

    Shell.Config { id: config }
    Shell.AppearanceSettings {
        id: appearance
        visible: false
        width: test.width
        theme: config
    }
    Component { id: wallpaperSettingsPage; Standalone.NativeWallpaperSettings { width: 640; theme: config } }
    Component { id: nativeWallpaper; Standalone.NativeWallpaper { width: 160; height: 160; theme: config } }
    Component { id: lazyAppearance; Shell.AppearanceSettings { width: 800; theme: config; selectedSection: "widgets" } }
    readonly property var store: findChild(config, "settingsStore")
    SignalSpy { id: pinnedSpy; target: config; signalName: "pinnedAppsChanged" }
    // Attach after Config has initialized its object-valued settings. Early
    // property notifications can re-enter bindings while SignalSpy connects.
    SignalSpy { id: layersSpy; target: config.settingsLoaded ? config : null; signalName: "effectLayersChanged" }
    SignalSpy { id: materialsSpy; target: config.settingsLoaded ? config : null; signalName: "surfaceMaterialsChanged" }
    SignalSpy { id: paletteSpy; target: config.settingsLoaded ? config : null; signalName: "paletteChanged" }
    SignalSpy { id: editingSpy; target: config; signalName: "editingOptionsChanged" }
    SignalSpy { id: decodeSizeSpy; signalName: "decodeSizeChanged" }
    function init() {
        failOnWarning(/Binding loop detected/);
        config.pendingOptions = null;
        config.queuedOptions = null;
        config.settingsWritable = true;
        config.applyOptions(config.normalized({}));
        config.settingsMessage = "";
        config.messageSticky = false;
        store.writeCount = 0;
        store.persistedText = "";
        appearance.visible = false;
        appearance.selectedSection = "appearance";
    }
    function test_reentrant_handoff_preserves_successor_and_terminal_retry() {
        tryCompare(config, "settingsLoaded", true);
        let appended = false;
        const duringHandoff = () => {
            if (config.pendingOptions && !appended) {
                appended = true;
                verify(config.setOption("memo","handoff successor"));
            }
        };
        config.pendingOptionsChanged.connect(duringHandoff);
        try {
            verify(config.setOption("flavour","Mint"));
            verify(appended);
            compare(store.writeCount,1);
            compare(JSON.parse(store.pendingText).memo,"");
            compare(config.editingOptions.memo,"handoff successor");
            verify(config.queuedOptions !== null);
        } finally {
            config.pendingOptionsChanged.disconnect(duringHandoff);
        }
        store.finishSave();
        tryCompare(store,"writeCount",2);
        compare(JSON.parse(store.pendingText).memo,"handoff successor");
        store.finishSave();
        compare(config.memo,"handoff successor");
        compare(config.flavour,"Mint");

        let fromTerminal = false;
        const afterSave = snapshot => {
            if (!fromTerminal) {
                fromTerminal = true;
                verify(config.setOption("memo","terminal successor"));
                compare(store.writeCount,3,"never start FileView inside completion");
            }
        };
        config.optionsSaved.connect(afterSave);
        try {
            verify(config.setOption("textScale",1.2));
            store.finishSave();
            verify(fromTerminal);
        } finally {
            config.optionsSaved.disconnect(afterSave);
        }
        tryCompare(store,"writeCount",4);
        store.finishSave();
        compare(config.memo,"terminal successor");
        compare(config.textScale,1.2);
    }
    function test_failure_observer_retries_from_durable_snapshot() {
        tryCompare(config,"settingsLoaded",true);
        verify(config.setOption("memo","failed draft"));
        verify(config.setOption("flavour","Mint"));
        let retried = false;
        const retry = () => {
            retried = config.setOption("memo","retry");
            compare(store.writeCount,1);
        };
        config.optionsSaveFailed.connect(retry);
        try { store.failSave(); }
        finally { config.optionsSaveFailed.disconnect(retry); }
        verify(retried);
        tryCompare(store,"writeCount",2);
        const value = JSON.parse(store.pendingText);
        compare(value.memo,"retry");
        compare(value.flavour,"Strawberry","failed queued appearance cannot leak into retry");
        store.finishSave();
        compare(config.memo,"retry");
    }
    function test_only_selected_font_family_requests_files() {
        tryCompare(config, "settingsLoaded", true);
        const regular = findChild(config, "roundedRegularFont");
        const bold = findChild(config, "roundedBoldFont");
        const suit = findChild(config, "suitFont");
        verify(regular && bold && suit);
        verify(config.roundedFontRequested);
        verify(String(regular.source).endsWith("NanumSquareRoundR.ttf"));
        verify(String(bold.source).endsWith("NanumSquareRoundB.ttf"));
        tryCompare(config, "roundedFontReady", true);
        verify(!config.suitFontRequested);
        compare(String(suit.source), "");
        compare(config.fontFamily, regular.name);
        compare(config.fontAxes(700), {});
        verify(config.setOption("fontChoice", "suit"));
        verify(config.roundedFontRequested, "uncommitted selection does not change fonts");
        store.finishSave();
        verify(!config.roundedFontRequested);
        verify(String(regular.source).endsWith("NanumSquareRoundR.ttf"));
        verify(String(bold.source).endsWith("NanumSquareRoundB.ttf"));
        verify(String(suit.source).endsWith("SUIT-Variable.ttf"));
        tryCompare(config, "suitFontReady", true);
        compare(config.fontFamily, suit.name);
        compare(config.fontAxes(700), {wght: 700});
        verify(config.setOption("fontChoice", "system"));
        store.finishSave();
        verify(!config.roundedFontRequested && !config.suitFontRequested);
        verify(String(suit.source).endsWith("SUIT-Variable.ttf"));
        compare(config.fontAxes(700), {});
        verify(config.setOption("fontChoice", "rounded"));
        store.finishSave();
        tryCompare(config, "roundedFontReady", true);
        compare(config.fontFamily, regular.name);
        verify(String(suit.source).endsWith("SUIT-Variable.ttf"));
    }

    function test_hidden_appearance_uses_current_snapshot_when_opened() {
        appearance.visible = false;
        verify(config.setOptions({roundedEdges: false, graphicsQuality: "detail"}));
        compare(appearance.optionsSnapshot.graphicsQuality, "detail");
        compare(appearance.optionsSnapshot.roundedEdges, false);
        store.finishSave();
        appearance.visible = true;
        appearance.selectedSection = "behavior";
        tryCompare(findChild(appearance, "graphicsQuality"), "current", "detail");
        tryCompare(findChild(appearance, "edgeRadiusSlider"), "enabled", false);
        verify(config.setOption("roundedEdges", true));
        tryCompare(findChild(appearance, "edgeRadiusSlider"), "enabled", true);
        store.finishSave();
    }

    function test_favorite_folders_commit_and_private_profile() {
        verify(config.setOptions({favoriteFolders: ["/home/Work", "/home/work", "/home/Work/"]}));
        compare(config.favoriteFolders.length, 0);
        store.finishSave();
        compare(config.favoriteFolders, ["/home/Work", "/home/work"]);
        compare(JSON.parse(store.persistedText).favoriteFolders, ["/home/Work", "/home/work"]);
        compare(JSON.parse(config.exportCustomization()).settings.favoriteFolders, undefined);
        verify(config.applyPreset("focus"));
        flushAll();
        compare(config.favoriteFolders, ["/home/Work", "/home/work"]);
        verify(config.resetCustomization());
        flushAll();
        compare(config.favoriteFolders, ["/home/Work", "/home/work"]);
        verify(config.setOption("favoriteFolders", ["/home/work"]));
        store.failSave();
        compare(config.favoriteFolders, ["/home/Work", "/home/work"]);
    }

    function test_graphics_quality_persists_and_presets_leave_it_alone() {
        verify(config.setOption("graphicsQuality", "simple"));
        compare(config.editingOptions.graphicsQuality, "simple");
        compare(config.graphicsQuality, "balanced");
        store.finishSave();
        compare(config.graphicsQuality, "simple");
        verify(config.applyPreset("focus"));
        flushAll();
        compare(config.graphicsQuality, "simple");
        verify(config.resetCustomization());
        flushAll();
        compare(config.graphicsQuality, "simple");
        compare(config.animationsEnabled, true);
    }

    function test_battery_quality_override_is_optional_and_not_persisted_as_runtime_state() {
        verify(config.setOptions({graphicsQuality: "detail", graphicsOnBattery: true}));
        flushAll();
        compare(config.effectiveGraphicsQuality, "detail");
        const writes = store.writeCount;
        config.onBatteryPower = true;
        compare(config.effectiveGraphicsQuality, "simple");
        compare(config.graphicsQuality, "detail");
        compare(config.editingOptions.graphicsQuality, "detail");
        compare(config.editingOptions.onBatteryPower, undefined);
        compare(store.writeCount, writes);
        config.onBatteryPower = false;
        compare(config.effectiveGraphicsQuality, "detail");
        compare(store.writeCount, writes);
        config.applyPreset("focus");
        flushAll();
        compare(config.graphicsOnBattery, true);
    }

    function test_direct_batch_publishes_one_complete_editing_snapshot() {
        const snapshots = [];
        const observe = () => snapshots.push([config.editingOptions.flavour, config.editingOptions.islandWidth]);
        config.editingOptionsChanged.connect(observe);
        try {
            config.applyOptions({flavour: "Mint", islandWidth: 420});
            compare(snapshots.length, 1);
            compare(snapshots[0], ["Mint", 420]);
            compare(config.editingOptions.flavour, "Mint");
            compare(config.editingOptions.islandWidth, 420);
            config.flavour = "Cream";
            compare(config.editingOptions.flavour, "Cream", "direct updates remain synchronous");
        } finally {
            config.editingOptionsChanged.disconnect(observe);
        }
    }

    function test_batch_is_atomic_and_applied_only_after_success() {
        verify(config.setOptions({flavour: "Mint", islandWidth: 420, widgetEnabled: ["memo"]}));
        compare(store.writeCount, 1);
        compare(config.flavour, "Strawberry");
        compare(config.islandWidth, 360);
        store.finishSave();
        compare(config.flavour, "Mint");
        compare(config.islandWidth, 420);
        compare(config.widgetEnabled.join(","), "memo");
    }
    function test_rapid_edits_preserve_prior_pending_choices() {
        config.setOption("flavour", "Mint");
        config.setOption("islandWidth", 400);
        config.setOption("fontChoice", "system");
        compare(store.writeCount, 1);
        store.finishSave();
        compare(config.flavour, "Mint");
        compare(config.islandWidth, 360);
        tryCompare(store, "writeCount", 2);
        store.finishSave();
        compare(config.flavour, "Mint");
        compare(config.islandWidth, 400);
        compare(config.fontChoice, "system");
        compare(config.useSystemFont, true);
        compare(JSON.parse(store.persistedText).islandWidth, 400);
    }
    function test_action_results_clear_when_their_sheet_closes_but_errors_stay() {
        verify(config.setOptions({flavour: "Mint"}, "프리셋을 적용했습니다."));
        store.finishSave();
        verify(config.settingsMessage.length > 0, "the result is shown on the open sheet");
        config.dismissNotice();
        compare(config.settingsMessage, "", "a later sheet does not repeat an old result");
        config.setOption("flavour", "Cream");
        store.failSave();
        verify(config.settingsMessage.indexOf("저장하지 못했습니다") >= 0);
        config.dismissNotice();
        verify(config.settingsMessage.indexOf("저장하지 못했습니다") >= 0, "a write failure stays visible");
        config.setOptions({flavour: "Mint"}, "바꿨습니다.");
        tryVerify(() => config.pendingOptions !== null, 2000);
        store.finishSave();
        compare(config.settingsMessage, "바꿨습니다.");
        config.dismissNotice();
        compare(config.settingsMessage, "", "a later success replaces the error");
    }
    function test_failed_write_keeps_last_saved_state() {
        config.setOption("flavour", "Mint");
        store.finishSave();
        config.setOption("flavour", "Cream");
        config.setOption("islandWidth", 440);
        store.failSave();
        compare(config.flavour, "Mint");
        compare(config.islandWidth, 360);
        compare(config.pendingOptions, null);
        compare(config.queuedOptions, null);
        verify(config.settingsMessage.indexOf("저장하지 못했습니다") >= 0);
        config.setOption("islandWidth", 420);
        store.finishSave();
        compare(config.flavour, "Mint");
        compare(config.islandWidth, 420);
    }
    function test_option_copy_shares_task_snapshot_only() {
        const items = Array.from({length:100}, (_, i) => ({id:"task-"+i,text:"작업 "+i,done:false}));
        config.applyOptions(config.normalized({tasks:items,pinnedApps:["firefox"]}));
        const saved = config.editingOptions.tasks;
        const copy = config.currentOptions();
        verify(copy.tasks === saved);
        copy.pinnedApps.push("kate");
        compare(config.pinnedApps.join(","), "firefox");
        verify(config.setOption("memo", "새 메모"));
        verify(config.editingOptions.tasks === saved);
        const newer = saved.map((item,i) => i === 0
            ? {id:item.id,text:"변경된 할 일",done:item.done} : item);
        verify(config.setOption("tasks", newer));
        const queued = config.editingOptions.tasks;
        verify(queued !== saved);
        verify(config.setOption("flavour", "Mint"));
        verify(config.editingOptions.tasks === queued);
        compare(saved[0].text, "작업 0");
        store.finishSave();
        tryCompare(store, "writeCount", 2);
        store.finishSave();
        verify(config.editingOptions.tasks === queued);
        compare(config.tasks.length, 100);
        compare(config.tasks[0].text, "변경된 할 일");
        compare(JSON.parse(store.persistedText).tasks[0].text, "변경된 할 일");
        compare(config.memo, "새 메모");
        compare(config.flavour, "Mint");
    }
    function test_saved_snapshot_does_not_roll_the_optimistic_task_list_back() {
        const values = [{id: "first", text: "저장할 할 일", done: false}];
        config.setOption("tasks", values);
        const seen = [];
        const observe = () => seen.push(config.editingOptions.tasks.length);
        config.editingOptionsChanged.connect(observe);
        try {
            store.finishSave();
            compare(config.tasks.length, 1);
            verify(seen.every(count => count === 1), "saving must not expose the previous empty task model");
            config.setOption("tasks", values.concat([{id: "second", text: "이어 적은 할 일", done: false}]));
            config.setOption("flavour", "Mint");
            const newest = config.editingOptions.tasks;
            store.finishSave();
            verify(config.editingOptions.tasks === newest, "committing an earlier write preserves queued task identity");
            tryCompare(store, "writeCount", 3);
            store.finishSave();
            verify(config.editingOptions.tasks === newest);
        } finally {
            config.editingOptionsChanged.disconnect(observe);
        }
    }
    function test_presets_preserve_private_state_and_profile_names() {
        config.applyOptions(config.normalized({memo: "보관할 메모", tasks: [{id: "private", text: "보관할 할 일", done: true}],
            pinnedApps: ["my.app"], doNotDisturb: true, shellNotifications: true}));
        verify(config.saveProfile("작업용"));
        store.finishSave();
        compare(config.customProfiles.length, 1);
        verify(!config.saveProfile(" 작업용 "));
        config.applyPreset("focus");
        store.finishSave();
        compare(config.flavour, "Mint");
        compare(config.memo, "보관할 메모");
        compare(config.pinnedApps[0], "my.app");
        compare(config.doNotDisturb, true);
        compare(config.shellNotifications, true);
        compare(config.tasks[0].text, "보관할 할 일");
        compare(JSON.parse(config.exportCustomization()).settings.tasks, undefined);
        config.applyProfile("작업용");
        store.finishSave();
        compare(config.flavour, "Strawberry");
        config.removeProfile("작업용");
        store.finishSave();
        compare(config.customProfiles.length, 0);
        config.resetCustomization();
        store.finishSave();
        compare(config.tasks[0].done, true, "resetting appearance preserves private tasks");
    }
    function flushAll() {
        for (let i = 0; i < 8 && config.savingSettings; i++) {
            if (config.pendingOptions) store.finishSave();
            wait(0);
        }
        compare(config.savingSettings, false);
    }
    function test_presets_and_reset_keep_accessibility_and_behaviour() {
        config.setOptions({reducedMotion: true, animationsEnabled: false, touchGesturesEnabled: false,
                           dockAutoHide: false, weatherUnits: "fahrenheit", fades: false, flavour: "Lavender"});
        flushAll();
        for (const id of ["soft", "focus", "evening", "minimal", "planner", "listening"]) {
            verify(config.applyPreset(id));
            flushAll();
            compare(config.reducedMotion, true, id);
            compare(config.animationsEnabled, false, id);
            compare(config.touchGesturesEnabled, false, id);
            compare(config.dockAutoHide, false, id);
            compare(config.weatherUnits, "fahrenheit", id);
            compare(config.fades, false, id);
        }
        // A saved preset (which stores these keys) does not switch them either.
        config.setOptions({reducedMotion: false});
        flushAll();
        verify(config.saveProfile("움직임 켬"));
        flushAll();
        config.setOptions({reducedMotion: true});
        flushAll();
        verify(config.applyProfile("움직임 켬"));
        flushAll();
        compare(config.reducedMotion, true);
        verify(config.resetCustomization());
        flushAll();
        compare(config.flavour, "Strawberry", "the look is reset");
        compare(config.reducedMotion, true);
        compare(config.touchGesturesEnabled, false);
        compare(config.dockAutoHide, false);
        compare(config.weatherUnits, "fahrenheit");
        verify(config.settingsMessage.indexOf("그대로") >= 0, "the message says what was kept");
    }
    function test_preset_undo_says_it_restored_the_previous_settings() {
        appearance.selectedSection = "profiles";
        appearance.visible = true;
        wait(20);
        const presets = findChild(appearance, "presetSettings");
        verify(presets.applyWithUndo(() => config.applyPreset("planner"), "하루 계획"));
        flushAll();
        verify(presets.canUndo);
        mouseClick(findChild(appearance, "undoCustomization"));
        flushAll();
        compare(config.settingsMessage, "이전 설정으로 되돌렸습니다.");
        compare(config.flavour, "Strawberry");
    }
    function test_undoing_a_preset_or_reset_keeps_behaviour_changed_since() {
        appearance.selectedSection = "profiles";
        appearance.visible = true;
        wait(20);
        const presets = findChild(appearance, "presetSettings");
        for (const apply of [() => config.applyPreset("soft"), () => config.resetCustomization()]) {
            config.setOptions({flavour: "Lavender", reducedMotion: false, touchGesturesEnabled: true});
            flushAll();
            verify(presets.applyWithUndo(apply, "x"));
            flushAll();
            // Turned on after the preset: undo must not switch it back off.
            config.setOptions({reducedMotion: true, touchGesturesEnabled: false});
            flushAll();
            verify(presets.canUndo);
            mouseClick(findChild(appearance, "undoCustomization"));
            flushAll();
            compare(config.flavour, "Lavender", "the look comes back");
            compare(config.reducedMotion, true);
            compare(config.touchGesturesEnabled, false);
            compare(presets.canUndo, false);
        }
        // An import is undone completely, behaviour included.
        config.setOptions({flavour: "Mint", reducedMotion: false});
        flushAll();
        const imported = JSON.stringify({format: "marshmallow-customization", version: 1, settings: {flavour: "Cream", reducedMotion: true}});
        verify(presets.applyWithUndo(() => config.importCustomization(imported), "가져온 설정", true));
        flushAll();
        compare(config.reducedMotion, true);
        mouseClick(findChild(appearance, "undoCustomization"));
        flushAll();
        compare(config.flavour, "Mint");
        compare(config.reducedMotion, false);
    }
    function test_sections_are_built_when_first_shown_and_then_kept() {
        const page = createTemporaryObject(lazyAppearance, test);
        verify(findChild(page, "widgetBoardChoices") !== null);
        compare(findChild(page, "themeStudio"), null, "opening 위젯 does not build the theme studio");
        compare(findChild(page, "presetSettings"), null);
        const behavior = findChild(page, "behaviorSection");
        verify(behavior !== null);
        compare(behavior.item, null, "opening widgets does not construct behavior controls");
        page.selectedSection = "profiles";
        const presets = findChild(page, "presetSettings");
        verify(presets !== null);
        verify(presets.applyWithUndo(() => config.applyPreset("planner"), "하루 계획"));
        flushAll();
        page.selectedSection = "appearance";
        verify(findChild(page, "themeStudio") !== null);
        page.selectedSection = "profiles";
        compare(findChild(page, "presetSettings"), presets, "a visited section keeps its state");
        verify(presets.canUndo);
        compare(behavior.item, null);
        page.selectedSection = "behavior";
        const grid = behavior.item;
        verify(grid !== null);
        verify(findChild(page, "highContrastToggle") !== null);
        verify(findChild(page, "reduceTransparencyToggle") !== null);
        verify(findChild(page, "reducedMotionToggle") !== null);
        page.selectedSection = "appearance";
        page.selectedSection = "motion";
        compare(behavior.item, grid, "the motion alias reuses the first behavior grid");
        compare(findChild(page, "presetSettings"), presets);
    }

    function test_direct_behavior_route_only_builds_its_section() {
        const page = createTemporaryObject(lazyAppearance, test, {selectedSection: "behavior"});
        verify(page !== null);
        compare(findChild(page, "themeStudio"), null);
        compare(findChild(page, "widgetBoardChoices"), null);
        const loader = findChild(page, "behaviorSection");
        const grid = loader.item;
        verify(grid !== null);
        const contrast = findChild(page, "highContrastToggle");
        verify(contrast !== null && contrast.visible && contrast.enabled);
        verify(config.setOption("highContrast", true));
        tryCompare(contrast, "current", true);
        flushAll();
        page.selectedSection = "appearance";
        compare(loader.item, grid, "the initial behavior page survives its first tab switch");
        page.selectedSection = "behavior";
        compare(findChild(page, "highContrastToggle"), contrast);
    }
    function test_unrelated_save_notifies_only_what_changed() {
        config.setOptions({effectLayers: ["prism"], pinnedApps: ["firefox"], colorMode: "accent", customAccent: "#3978BA"});
        store.finishSave();
        for (const spy of [pinnedSpy, layersSpy, materialsSpy, paletteSpy, editingSpy]) spy.clear();
        verify(config.setOption("memo", "우유"));
        compare(config.editingOptions, config.pendingOptions, "reading the request makes no copy");
        store.finishSave();
        compare(config.memo, "우유");
        compare(pinnedSpy.count, 0);
        compare(layersSpy.count, 0);
        compare(materialsSpy.count, 0);
        compare(paletteSpy.count, 0, "the accent search is not redone for a memo save");
        // One change for the request; the landed save keeps that same snapshot.
        compare(editingSpy.count, 1, "readers wake once per save");
        const landed = config.editingOptions;
        compare(landed.memo, "우유");
        wait(0);
        compare(config.editingOptions, landed, "an idle re-read keeps the identity");
        // A value set outside a save is still seen.
        config.applyOptions({memo: "직접"});
        compare(config.editingOptions.memo, "직접");
        const copy = config.currentOptions();
        copy.pinnedApps.push("changed");
        compare(config.pinnedApps.length, 1, "currentOptions() stays a private copy");
    }
    function test_layout_and_personal_card_settings_survive_save() {
        const values = {controlCenterShortcuts: ["tools", "memo"], controlCenterHidden: ["weather"],
                        islandSize: "compact", islandTopMargin: "relaxed", ddayTitle: "여행",
                        ddayDate: "2028-02-29", habitTitle: "독서", habitCount: 2, habitGoal: 3};
        verify(config.setOptions(values));
        store.finishSave();
        for (const key of Object.keys(values)) compare(config[key], values[key], key);
    }
    function test_persisted_snapshot_covers_exact_schema_keys() {
        compare(Object.keys(config.propertyOptions()).sort(), Object.keys(config.normalized({})).sort());
        compare(config.propertyOptions().motionOverrides, config.motionOverrides);
        const oldOrder = ["weather", "tasks", "calendar", "media", "memo", "timer", "clock"];
        const upgraded = config.normalized({widgetOrder: oldOrder, widgetEnabled: ["memo"]});
        compare(upgraded.widgetOrder, oldOrder.concat(["system", "shortcuts", "dday", "habit"]));
        compare(upgraded.widgetEnabled, ["memo"]);
    }
    function test_motion_edit_snapshot_is_stable_across_persisted_and_pending_values() {
        const initial = config.editingOptions;
        compare(config.editingOptions, initial);
        verify(config.setMotionOption("dockGestureSpring", 1.6));
        const pending = config.editingOptions;
        compare(pending.motionOverrides.dockGestureSpring, 1.6);
        compare(pending, config.pendingOptions);
        store.finishSave();
        compare(config.editingOptions, pending, "saved request retains its exact identity");
        verify(config.setMotionOption("notificationsGestureResistance", 0.5));
        const next = config.editingOptions;
        compare(next.motionOverrides.dockGestureSpring, 1.6);
        compare(next.motionOverrides.notificationsGestureResistance, 0.5);
        store.finishSave();
        compare(config.editingOptions, next);
        config.applyOptions({memo: "직접 변경"});
        const direct = config.editingOptions;
        compare(direct.memo, "직접 변경");
        compare(config.editingOptions, direct, "direct property reads keep the computed snapshot");
        compare(direct.motionOverrides.dockGestureSpring, 1.6);
    }
    function test_bad_import_does_not_write_or_change_choices() {
        verify(!config.importCustomization("null"));
        verify(!config.importCustomization('{"format":"marshmallow-customization","version":1,"settings":{"islandWidth":999}}'));
        compare(store.writeCount, 0);
        compare(config.islandWidth, 360);
        verify(config.importCustomization('{"format":"marshmallow-customization","version":1,"settings":{"islandWidth":420}}'));
        compare(store.writeCount, 1);
        store.finishSave();
        compare(config.islandWidth, 420);
    }
    function test_future_schema_is_not_overwritten() {
        config.settingsWritable = false;
        verify(!config.setOption("flavour", "Mint"));
        compare(store.writeCount, 0);
        compare(config.flavour, "Strawberry");
    }
    function test_unknown_keys_and_invalid_batches_are_not_written() {
        verify(!config.setOption("unrecognized", true));
        verify(!config.setOption("schemaVersion", 999));
        verify(!config.setOptions(null));
        verify(!config.setOptions([]));
        compare(store.writeCount, 0);
        compare(config.schemaVersion, 5);
    }
    function test_edge_radius_editor_tracks_pending_and_saved_visibility() {
        // The behavior tab mounts the radius control, whose enabled state
        // follows pending and saved rounded-edge choices.
        config.applyOptions(config.normalized({roundedEdges:false, edgeRadius:16}));
        appearance.visible = true;
        appearance.selectedSection = "behavior";
        const slider = findChild(appearance, "edgeRadiusSlider");
        verify(slider !== null);
        tryCompare(slider, "enabled", false);
        verify(config.setOption("roundedEdges", true));
        tryCompare(slider, "enabled", true);
        store.finishSave();
        tryCompare(slider, "enabled", true);
        verify(config.setOption("roundedEdges", false));
        tryCompare(slider, "enabled", false);
        store.finishSave();
        tryCompare(slider, "enabled", false);
        compare(config.edgeRadius, 16);
    }
    function test_two_rapid_toggles_return_to_original_choice() {
        verify(config.toggleOption("islandEnabled"));
        verify(config.toggleOption("islandEnabled"));
        store.finishSave();
        compare(config.islandEnabled, false);
        tryCompare(store, "writeCount", 2);
        store.finishSave();
        compare(config.islandEnabled, true);
    }
    function test_rapid_material_choices_can_return_before_save_finishes() {
        appearance.visible = true;
        findChild(appearance, "themeStudio").mode = "mix";
        waitForRendering(appearance);
        const wallpaper = findChild(appearance, "material_wallpaper");
        const milk = findChild(appearance, "material_milk");
        mouseClick(wallpaper, wallpaper.width / 2, wallpaper.height / 2);
        compare(wallpaper.chosen, true, "controls show the requested choice");
        compare(config.material, "milk", "surfaces stay at the saved choice");
        mouseClick(milk, milk.width / 2, milk.height / 2);
        compare(milk.chosen, true);
        compare(config.currentOptions().material, "milk");
        store.finishSave();
        tryCompare(store, "writeCount", 2);
        store.finishSave();
        compare(config.material, "milk");
    }
    function test_slider_right_then_left_can_return_before_save_finishes() {
        config.applyOptions(config.normalized({appearanceMode: "evening", animationsEnabled: false}));
        appearance.visible = true;
        waitForRendering(appearance);
        const slider = findChild(appearance, "nightStartHourSlider");
        slider.forceActiveFocus(Qt.TabFocusReason);
        keyClick(Qt.Key_Right);
        compare(slider.value, 20);
        compare(config.nightStartHour, 19);
        compare(config.editingOptions.nightStartHour, 20);
        keyClick(Qt.Key_Left);
        compare(slider.value, 19);
        compare(config.editingOptions.nightStartHour, 19);
        store.finishSave();
        tryCompare(store, "writeCount", 2);
        store.finishSave();
        compare(config.nightStartHour, 19);
    }
    function test_failed_import_preserves_previous_successful_undo() {
        appearance.selectedSection = "profiles";
        appearance.visible = true;
        waitForRendering(appearance);
        mouseClick(findChild(appearance, "preset_focus"));
        store.finishSave();
        compare(config.flavour, "Mint");
        const presets = findChild(appearance, "presetSettings");
        compare(JSON.parse(presets.previousSettings).settings.flavour, "Strawberry");
        presets.backupOpen = true;
        waitForRendering(appearance);
        const transfer = findChild(appearance, "customizationJson");
        transfer.text = "{";
        mouseClick(findChild(appearance, "importCustomization"));
        verify(config.settingsMessage.indexOf("JSON") >= 0, "the invalid import action was handled");
        compare(store.writeCount, 1);
        compare(JSON.parse(presets.previousSettings).settings.flavour, "Strawberry");
        waitForRendering(appearance);
        mouseClick(findChild(appearance, "undoCustomization"));
        store.finishSave();
        compare(config.flavour, "Strawberry");
    }
    function test_undo_can_retry_after_a_failed_save() {
        appearance.selectedSection = "profiles";
        appearance.visible = true;
        waitForRendering(appearance);
        mouseClick(findChild(appearance, "preset_focus"));
        store.finishSave();
        compare(config.flavour, "Mint");
        const presets = findChild(appearance, "presetSettings");
        const previous = presets.previousSettings;
        const undo = findChild(appearance, "undoCustomization");
        // The undo bar appears above the presets once the change is saved.
        waitForRendering(appearance);
        verify(undo.enabled);
        mouseClick(undo);
        compare(store.writeCount, 2);
        compare(undo.enabled, false, "a pending undo is not submitted twice");
        store.failSave();
        compare(config.flavour, "Mint");
        compare(presets.previousSettings, previous, "the restore target survives a write failure");
        verify(undo.enabled, "failed undo can be retried");
        mouseClick(undo);
        // The identical retry is written once FileView's failed cache is reloaded.
        tryCompare(store, "writeCount", 3);
        store.finishSave();
        compare(config.flavour, "Strawberry");
        compare(undo.enabled, false, "successful undo no longer needs another write");
    }
    function test_widget_layout_reports_are_runtime_only() {
        const report = {width:1000,height:600,columns:1,compact:false,autoCompact:false,
            cards:[{id:"clock",x:0,y:0,width:368,height:150}],omitted:["memo"]};
        const writes = store.writeCount;
        config.reportWidgetLayout("DP-1",report);
        compare(config.widgetLayouts["DP-1"].width,1000);
        verify(!Object.prototype.hasOwnProperty.call(config.editingOptions,"widgetLayouts"));
        verify(!JSON.stringify(JSON.parse(config.exportCustomization()).settings).includes("DP-1"));
        const first = config.allocateWidgetLayoutOwner();
        const second = config.allocateWidgetLayoutOwner();
        config.reportWidgetLayout("DP-1",report,first);
        config.reportWidgetLayout("DP-1",Object.assign({},report,{width:1600}),second);
        config.reportWidgetLayout("DP-1",null,first);
        config.reportWidgetLayout("DP-1",report,first);
        compare(config.widgetLayouts["DP-1"].width,1600);
        compare(config.widgetOverflow["DP-1"].join(),"memo");
        config.reportWidgetLayout("DP-1",null,second);
        compare(Object.keys(config.widgetLayouts).length,0);
        compare(Object.keys(config.widgetOverflow).length,0);
        // Clearing a report does not relinquish the newer owner's watermark.
        config.reportWidgetLayout("DP-1",report,first);
        compare(Object.keys(config.widgetLayouts).length,0);
        config.reportWidgetLayout("DP-1",report,second);
        compare(config.widgetOverflow["DP-1"].join(),"memo");
        config.releaseWidgetLayout("DP-1",second);
        config.reportWidgetLayout("DP-1",report,second);
        compare(Object.keys(config.widgetLayouts).length,0);
        const third = config.allocateWidgetLayoutOwner();
        config.reportWidgetLayout("DP-1",report,third);
        config.releaseWidgetLayout("DP-1",first);
        compare(config.widgetLayouts["DP-1"].width,1000);
        config.releaseWidgetLayout("DP-1",third);
        compare(Object.keys(config.widgetLayouts).length,0);
        compare(Object.keys(config.widgetOverflow).length,0);
        compare(store.writeCount,writes);
    }
    function test_icon_profile_can_be_layered_without_touching_visual_or_private_state() {
        config.applyOptions(config.normalized({appIconMode:"pack",appIconTheme:"Dessert",
            appIconOverlay:true,flavour:"Lavender",memo:"비공개"}));
        verify(config.saveProfile("아이콘 모듈"));
        flushAll();
        config.setOptions({appIconMode:"original",appIconTheme:"Other",appIconOverlay:false,flavour:"Cream"});
        flushAll();
        verify(config.applyProfile("아이콘 모듈","icons"));
        flushAll();
        compare(config.appIconMode,"pack");
        compare(config.appIconTheme,"Dessert");
        verify(config.appIconOverlay);
        compare(config.flavour,"Cream");
        compare(config.memo,"비공개");
        const exported = JSON.parse(config.exportNamedProfile("아이콘 모듈","icons")).settings;
        compare(Object.keys(exported).sort().join(","),"appIconMode,appIconOverlay,appIconTheme");
        compare(exported.appIconTheme,"Dessert");
        compare(exported.memo,undefined);
    }
    function test_saved_profile_scope_and_conflict_safe_undo() {
        config.applyOptions(config.normalized({flavour:"Lavender", motionDessert:"mochi",
            widgetEnabled:["memo","tasks"], widgetPosition:"bottom-right", fontChoice:"system", memo:"개인 메모"}));
        verify(config.saveProfile("모듈")); flushAll();
        config.setOptions({flavour:"Mint", motionDessert:"jelly", widgetEnabled:["clock"], widgetPosition:"top-left",
            fontChoice:"rounded", reducedMotion:true, highContrast:true}); flushAll();
        appearance.selectedSection = "profiles";
        appearance.visible = true;
        waitForRendering(appearance);
        const presets = findChild(appearance, "presetSettings");
        const scope = findChild(appearance, "savedProfileScope_layout");
        verify(scope.width >= 48 && scope.height >= 48);
        scope.forceActiveFocus(Qt.TabFocusReason); keyClick(Qt.Key_Space);
        compare(presets.profileScope, "layout");
        const writes = store.writeCount;
        const apply = findChild(appearance, "applySavedProfile_모듈");
        apply.forceActiveFocus(Qt.TabFocusReason); keyClick(Qt.Key_Space);
        flushAll();
        compare(store.writeCount, writes + 1);
        compare(config.widgetPosition, "bottom-right");
        compare(config.widgetEnabled.join(","), "memo,tasks");
        compare(config.flavour, "Mint");
        compare(config.motionDessert, "jelly");
        verify(config.highContrast && config.reducedMotion);
        config.setOptions({fontChoice:"suit", widgetPosition:"top-right"}); flushAll();
        verify(presets.canUndo);
        verify(presets.undoCustomization()); flushAll();
        compare(config.widgetEnabled.join(","), "clock");
        compare(config.widgetPosition, "top-right");
        compare(config.fontChoice, "suit");
        compare(config.memo, "개인 메모");
        verify(!presets.canUndo);
        const exported = JSON.parse(config.exportNamedProfile("모듈", "motion")).settings;
        compare(exported.motionDessert, "mochi");
        compare(exported.widgetPosition, undefined);
        compare(exported.reducedMotion, undefined);
        const count = store.writeCount;
        verify(!config.importCustomization(JSON.stringify({format:"marshmallow-customization", version:1,
            settings:{fontChoice:"system"}}), "", "motion"));
        compare(store.writeCount, count);
        verify(config.importCustomization(JSON.stringify({format:"marshmallow-customization", version:1,
            settings:{fontChoice:"system", reducedMotion:false, motionDessert:"mochi"}}), "", "motion"));
        flushAll();
        compare(config.motionDessert, "mochi");
        compare(config.fontChoice, "suit");
        verify(config.reducedMotion);
    }
    function test_failed_profile_replacement_keeps_previous_undo() {
        appearance.selectedSection = "profiles";
        appearance.visible = true;
        waitForRendering(appearance);
        const presets = findChild(appearance, "presetSettings");
        verify(presets.applyWithUndo(() => config.applyPreset("focus"), "집중")); flushAll();
        const prior = presets.previousSettings;
        verify(presets.applyWithUndo(() => config.applyPreset("evening"), "저녁"));
        store.failSave();
        compare(config.flavour, "Mint");
        compare(presets.previousSettings, prior);
        verify(presets.canUndo);
        verify(presets.undoCustomization()); flushAll();
        compare(config.flavour, "Strawberry");
        verify(!presets.canUndo);
    }
    function test_widget_order_and_selection_preserve_rapid_operations() {
        config.moveWidget("media", -1);
        config.toggleWidget("media");
        config.toggleWidget("clock");
        store.finishSave();
        tryCompare(store, "writeCount", 2);
        store.finishSave();
        compare(config.widgetOrder.join(","), "clock,timer,media,memo,calendar,tasks,weather,system,shortcuts,dday,habit");
        compare(config.widgetEnabled.join(","), "timer,media");
    }
    function test_customization_sections_have_touch_and_keyboard_navigation() {
        appearance.visible = true;
        waitForRendering(appearance);
        const tabs = findChild(appearance, "customizationSections");
        verify(tabs.height >= 48);
        compare(tabs.count, 5);
        mouseClick(tabs.itemAt(3));
        compare(appearance.selectedSection, "behavior");
        keyClick(Qt.Key_Left);
        compare(appearance.selectedSection, "island");
        const enabled = findChild(appearance, "islandEnabledToggle");
        verify(enabled.height >= 48);
        enabled.forceActiveFocus();
        keyClick(Qt.Key_Space);
        store.finishSave();
        compare(config.islandEnabled, false);
    }
    function test_widget_toggles_and_reorder_buttons() {
        appearance.selectedSection = "widgets";
        appearance.visible = true;
        waitForRendering(appearance);
        const toggle = findChild(appearance, "widgetToggle_memo");
        const up = findChild(appearance, "widgetUp_media");
        verify(toggle.height >= 48);
        verify(up.width >= 48 && up.height >= 48);
        mouseClick(toggle, toggle.width / 2, toggle.height / 2);
        store.finishSave();
        verify(config.widgetEnabled.indexOf("memo") >= 0);
        mouseClick(up, up.width / 2, up.height / 2);
        store.finishSave();
        compare(config.widgetOrder.join(","), "clock,timer,media,memo,calendar,tasks,weather,system,shortcuts,dday,habit");
    }
    function test_saved_app_popup_choices_can_be_turned_back_on_by_keyboard() {
        verify(config.setOption("notificationMutedApps", ["메일", "메신저"]));
        store.finishSave();
        appearance.selectedSection = "behavior";
        appearance.visible = true;
        waitForRendering(appearance);
        const caption = findChild(appearance, "notificationMutedAppsCaption");
        tryCompare(caption, "text", "알림 팝업을 끈 앱 2/32");
        const empty = findChild(appearance, "notificationMutedAppsEmpty");
        verify(!empty.visible);
        const first = findChild(appearance, "notificationMutedApp_0");
        compare(first.text, "메일");
        verify(first.width >= 48 && first.height >= 48);
        verify(first.toggle && !first.current, "a switch that reads as popups off");
        first.forceActiveFocus(Qt.TabFocusReason);
        keyClick(Qt.Key_Space);
        compare(config.editingOptions.notificationMutedApps, ["메신저"]);
        store.finishSave();
        compare(JSON.parse(store.persistedText).notificationMutedApps, ["메신저"]);
        compare(config.notificationMutedApps, ["메신저"]);
        tryVerify(() => { const row = findChild(appearance, "notificationMutedApp_0");
            return row && row.text === "메신저" && row.activeFocus; }, 1000, "focus moves to the next saved app");
        keyClick(Qt.Key_Space);
        store.finishSave();
        compare(JSON.parse(store.persistedText).notificationMutedApps, []);
        tryVerify(() => empty.visible, 1000, "the empty state explains how to add an app");
        compare(caption.text, "알림 팝업을 끈 앱");
        tryVerify(() => findChild(appearance, "shellNotificationsToggle").activeFocus, 1000,
                  "focus falls back to the notification switch");
    }
    function test_notification_retention_and_lock_privacy_are_saved() {
        appearance.selectedSection = "behavior";
        appearance.visible = true;
        waitForRendering(appearance);
        const retention = findChild(appearance, "notificationRetentionSelector");
        const privacy = findChild(appearance, "notificationLockPrivacyToggle");
        verify(retention && privacy);
        compare(retention.current, 0, "session-only history by default");
        compare(retention.options.map(option => option[1]), ["세션 동안", "1시간", "1일", "7일"]);
        verify(retention.height >= 48);
        verify(privacy.height >= 48 && privacy.width >= 48);
        verify(privacy.toggle && privacy.current, "hiding content while locked is on by default");
        retention.chosen(1440);
        store.finishSave();
        compare(JSON.parse(store.persistedText).notificationRetentionMinutes, 1440);
        compare(config.notificationRetentionMinutes, 1440);
        tryCompare(retention, "current", 1440);
        privacy.forceActiveFocus(Qt.TabFocusReason);
        keyClick(Qt.Key_Space);
        store.finishSave();
        compare(JSON.parse(store.persistedText).notificationLockPrivacy, false);
        compare(config.notificationLockPrivacy, false);
        tryCompare(privacy, "current", false);
        // Private choices: a look reset leaves them alone.
        verify(config.resetCustomization());
        flushAll();
        compare(config.notificationRetentionMinutes, 1440);
        compare(config.notificationLockPrivacy, false);
    }
    function test_keyboard_reorder_keeps_focus_on_the_arrow() {
        appearance.selectedSection = "widgets";
        appearance.visible = true;
        waitForRendering(appearance);
        findChild(appearance, "widgetUp_weather").forceActiveFocus(Qt.TabFocusReason);
        for (let step = 0; step < 3; step++) {
            keyClick(Qt.Key_Space);
            tryVerify(() => { const item = findChild(appearance, "widgetUp_weather"); return item && item.activeFocus; }, 1000,
                      "focus stays on the moved widget's arrow, step " + step);
            store.finishSave();
            tryVerify(() => { const item = findChild(appearance, "widgetUp_weather"); return item && item.activeFocus; }, 1000,
                      "and stays there once the order is saved, step " + step);
        }
        compare(config.widgetOrder.join(","), "clock,timer,memo,weather,media,calendar,tasks,system,shortcuts,dday,habit");
    }
    function test_widget_position_choices_are_never_cut_off() {
        appearance.selectedSection = "widgets";
        appearance.width = 700;
        appearance.visible = true;
        waitForRendering(appearance);
        for (const name of ["widgetPositionVertical", "widgetPositionHorizontal"]) {
            const control = findChild(appearance, name);
            verify(control.width < 400, "a half-width column");
            const texts = [];
            const collect = item => { for (const child of item.children) { if (child.hasOwnProperty("truncated")) texts.push(child); collect(child); } };
            collect(control);
            verify(texts.length >= 2);
            for (const text of texts) compare(text.truncated, false, text.text);
        }
        const horizontal = findChild(appearance, "widgetPositionHorizontal");
        mouseClick(horizontal, horizontal.width * 3 / 4, horizontal.height / 2);
        compare(config.editingOptions.widgetPosition, "top-right");
        const vertical = findChild(appearance, "widgetPositionVertical");
        mouseClick(vertical, vertical.width * 3 / 4, vertical.height / 2);
        compare(config.editingOptions.widgetPosition, "bottom-right");
        flushAll();
        appearance.width = test.width;
    }
    function test_named_profile_can_be_saved_from_keyboard() {
        appearance.selectedSection = "profiles";
        appearance.visible = true;
        waitForRendering(appearance);
        const name = findChild(appearance, "profileName");
        name.forceActiveFocus();
        name.text = "키보드 프리셋";
        keyClick(Qt.Key_Return);
        store.finishSave();
        compare(config.customProfiles.length, 1);
        compare(config.customProfiles[0].name, "키보드 프리셋");
    }

    function test_native_wallpaper_keeps_the_theme_under_transparent_media_data() {
        return [{tag: "animated", reducedMotion: false}, {tag: "reduced-motion", reducedMotion: true}];
    }

    function test_native_wallpaper_keeps_the_theme_under_transparent_media(data) {
        config.applyOptions(config.normalized({reducedMotion: data.reducedMotion}));
        const wallpaper = createTemporaryObject(nativeWallpaper, test, {mode: "media"});
        verify(wallpaper !== null);
        verify(waitForRendering(wallpaper));
        const backdrop = grabImage(wallpaper);
        const cornerX = Math.floor(backdrop.width * 0.05);
        const cornerY = Math.floor(backdrop.height * 0.05);
        const expectedCorner = backdrop.pixel(cornerX, cornerY);
        compare(expectedCorner.a, 1);

        wallpaper.mediaPath = Qt.resolvedUrl("../../companion-shell/icons/play.svg").toString();
        tryCompare(wallpaper, "mediaReady", true);
        tryCompare(findChild(wallpaper, "nativeWallpaperImage"), "opacity", 1);
        let composited;
        tryVerify(() => {
            composited = grabImage(wallpaper);
            const x = Math.floor(composited.width * 0.575);
            const y = Math.floor(composited.height * 0.5);
            return Qt.colorEqual(composited.pixel(x, y), "#212121");
        }, 5000, "the opaque part of the image is painted after the fade");
        compare(composited.pixel(cornerX, cornerY), expectedCorner,
                "the transparent corner still shows the theme");
    }

    function test_native_wallpaper_coalesces_resize_decode_requests() {
        const path = Qt.resolvedUrl("../../companion-shell/icons/play.svg").toString();
        const wallpaper = createTemporaryObject(nativeWallpaper, test, {mode: "media", mediaPath: path, width: 160, height: 160});
        verify(wallpaper !== null);
        tryCompare(wallpaper, "mediaReady", true);
        const still = findChild(wallpaper, "nativeWallpaperImage");
        const gif = findChild(wallpaper, "nativeWallpaperGif");
        const timer = findChild(wallpaper, "nativeWallpaperDecodeTimer");
        compare(wallpaper.decodeSize, Qt.size(160, 160));
        decodeSizeSpy.target = wallpaper;
        decodeSizeSpy.clear();
        for (let i = 1; i <= 60; ++i) {
            wallpaper.width = 160 + i;
            wallpaper.height = 160 + i * 2;
        }
        compare(decodeSizeSpy.count, 0, "intermediate geometry keeps the existing decoded size");
        compare(still.sourceSize, Qt.size(160, 160));
        verify(timer.running);
        tryCompare(wallpaper, "decodeSize", Qt.size(220, 280));
        compare(still.sourceSize, Qt.size(220, 280));
        compare(gif.sourceSize, Qt.size(220, 280));
        compare(decodeSizeSpy.count, 1, "only one final sourceSize change");
        tryCompare(wallpaper, "mediaReady", true);
        wallpaper.width = 300;
        verify(timer.running);
        wallpaper.mode = "theme";
        verify(!timer.running);
        compare(String(still.source), "");
        compare(String(gif.source), "");
        wallpaper.width = 350;
        wait(160);
        compare(decodeSizeSpy.count, 1, "inactive media performs no resize decoding");
        wallpaper.mode = "media";
        tryCompare(wallpaper, "decodeSize", Qt.size(350, 280));
        tryCompare(wallpaper, "mediaReady", true);
        compare(decodeSizeSpy.count, 2);
        decodeSizeSpy.target = null;
    }

    function test_native_wallpaper_waits_for_nonzero_geometry() {
        const wallpaper = createTemporaryObject(nativeWallpaper, test, {
            mode: "media", mediaPath: Qt.resolvedUrl("../../companion-shell/icons/play.svg").toString(),
            width: 0, height: 0
        });
        verify(wallpaper !== null);
        const still = findChild(wallpaper, "nativeWallpaperImage");
        verify(!wallpaper.decodeReady);
        compare(String(still.source), "");
        wallpaper.width = 160;
        compare(String(still.source), "");
        wallpaper.height = 160;
        tryCompare(wallpaper, "decodeSize", Qt.size(160, 160));
        tryCompare(wallpaper, "mediaReady", true);
    }

    function test_native_wallpaper_weather_is_created_only_on_first_use() {
        config.applyOptions(config.normalized({reducedMotion: true}));
        const wallpaper = createTemporaryObject(nativeWallpaper, test, {mode: "theme"});
        verify(wallpaper !== null);
        const loader = findChild(wallpaper, "nativeWallpaperWeatherLoader");
        verify(loader !== null);
        compare(loader.item, null);
        verify(findChild(wallpaper, "nativeWallpaperWeather") === null);
        wallpaper.mode = "media";
        compare(loader.item, null);
        wallpaper.mode = "weather";
        tryVerify(() => loader.item !== null);
        const scene = loader.item;
        tryCompare(scene, "visible", true);
        scene.elapsed = 42;
        scene.snowCover = 0.3;
        wallpaper.mode = "theme";
        compare(loader.item, scene);
        compare(scene.visible, false);
        verify(!scene.clockRunning);
        wallpaper.mode = "weather";
        compare(loader.item, scene);
        compare(scene.elapsed, 42);
        compare(scene.snowCover, 0.3);
    }

    function test_native_wallpaper_reports_an_invalid_saved_media_path() {
        failOnWarning(/URIError/);
        const wallpaper = createTemporaryObject(nativeWallpaper, test, {
            mode: "media",
            mediaPath: "/tmp/" + String.fromCharCode(0xd800) + ".png"
        });
        verify(wallpaper !== null);
        compare(wallpaper.mediaError, "invalid");
        verify(!wallpaper.mediaReady);
        compare(wallpaper.statusText, "이 컴퓨터에 있는 사진 경로를 넣어 주세요.");
        compare(wallpaper.inspectMedia("/tmp/🍓#?.png").source, "file:///tmp/%F0%9F%8D%93%23%3F.png");
    }

    // Wave 4A: the standalone wallpaper page drives the same item the desktop shows.
    function test_native_wallpaper_settings_follow_mode_palette_and_photo() {
        const page = createTemporaryObject(wallpaperSettingsPage, test);
        verify(page !== null);
        const preview = findChild(page, "wallpaperPreview");
        const artwork = findChild(page, "nativeWallpaperTheme");
        const mediaRow = findChild(page, "wallpaperMediaRow");
        const status = findChild(page, "wallpaperStatus");
        compare(preview.effectiveMode, "theme");
        verify(artwork.visible);
        verify(!mediaRow.visible);
        compare(findChild(page, "wallpaperModeChooser").current, "theme");
        // The artwork is drawn from the palette in use, not a fixed picture.
        compare(Qt.colorEqual(preview.base, config.wallpaper), true);
        verify(config.setOption("flavour", "Mint"));
        store.finishSave();
        tryVerify(() => Qt.colorEqual(preview.base, config.wallpaper));
        tryVerify(() => Qt.colorEqual(preview.accent, config.berry));
        // Reduced motion stops the drift without hiding the artwork.
        verify(config.setOption("reducedMotion", true));
        store.finishSave();
        tryCompare(preview, "driftRunning", false);
        verify(artwork.visible);

        page.choose("weather");
        compare(config.editingOptions.wallpaperMode, "weather");
        tryCompare(findChild(page, "nativeWallpaperWeather"), "visible", true);
        verify(!artwork.visible);
        store.finishSave();
        compare(config.wallpaperMode, "weather");

        page.choose("media");
        tryCompare(mediaRow, "visible", true);
        compare(status.text, "사진을 골라 주세요.");
        store.finishSave();
        // Invalid formats are now rejected before writing settings.
        page.editPath("/tmp/notes.txt");
        verify(!page.usePath());
        verify(findChild(page, "wallpaperPathProblem").text.includes("PNG"));
        compare(config.editingOptions.wallpaperMediaPath, "");
        compare(status.text, "사진을 골라 주세요.");
        verify(artwork.visible);
        // A local photo, given as a file URL, is saved as a plain path and covers the artwork.
        verify(config.setOption("reducedMotion", false));
        store.finishSave();
        page.editPath(Qt.resolvedUrl("../../art/Lockscreen-Landscape.png").toString());
        verify(page.usePath());
        verify(config.editingOptions.wallpaperMediaPath.startsWith("/"));
        tryCompare(preview, "mediaReady", true, 5000);
        const photo = findChild(page, "nativeWallpaperImage");
        verify(photo.opacity < 1, "the decoded photo starts fading in");
        verify(artwork.visible, "the artwork still fills the preview during the fade");
        tryCompare(photo, "opacity", 1);
        compare(photo.fillMode, Image.PreserveAspectCrop);
        compare(status.text, "Lockscreen-Landscape.png");
        store.finishSave();
        tryCompare(page, "submitting", false);
        verify(!page.draftDirty);
        compare(config.wallpaperMediaPath, config.editingOptions.wallpaperMediaPath);
        // A missing file leaves the theme artwork in place and says so.
        ignoreWarning(/Cannot open: file:\/\/\/nonexistent-marshmallow\/photo\.png/);
        page.editPath("/nonexistent-marshmallow/photo.png");
        verify(page.usePath());
        tryCompare(preview, "mediaError", "unreadable", 5000);
        verify(artwork.visible);
        compare(status.text, "사진을 열 수 없어요. 위치와 권한을 확인해 주세요.");
        store.finishSave();
        tryCompare(page, "submitting", false);
        compare(config.wallpaperMode, "media");
    }
}
