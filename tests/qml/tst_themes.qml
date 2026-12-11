// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/ThemeCatalog.js" as Catalog

Item {
    id: root
    width: 820
    height: 820
    Shell.Config { id: config }
    Shell.FocusScrollView {
        id: scroll
        x: 12
        y: 12
        width: 780
        height: 780
        Shell.AppearanceSettings {
            id: appearance
            width: scroll.availableWidth
            theme: config
            onSelectedSectionChanged: scroll.scrollToTop()
        }
    }
    Component {
        id: palettePickerComponent
        Shell.PalettePicker { theme: config; width: 340; x: 20; y: 20; z: 100 }
    }
    Component {
        id: specimenComponent
        Shell.MaterialSurface {
            theme: config
            x: 20; y: 20; z: 100
            width: 260; height: 150
            color: config.surfaceColor(false)
        }
    }
    Component {
        id: strongComponent
        Shell.TouchButton { theme: config; x: 20; y: 20; z: 100; width: 180; strong: true; text: "계속하기" }
    }
    Component {
        id: toastComponent
        Shell.ToastCard {
            theme: config
            width: 320
            note: ({urgency: 2, appName: "", summary: "중요한 알림", body: "", image: "", actions: []})
            center: ({iconFor: function(note) { return ""; }, clean: function(text) { return text; }})
        }
    }
    TestCase {
        id: test
        name: "ComposableThemes"
        when: windowShown
        readonly property var store: findChild(config, "settingsStore")
        readonly property var studio: findChild(appearance, "themeStudio")
        function init() {
            failOnWarning(/.*/);
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.settingsWritable = true;
            config.applyOptions(config.normalized({appearanceMode: "light", animationsEnabled: false, reducedMotion: true}));
            store.writeCount = 0;
            store.persistedText = "";
            appearance.selectedSection = "appearance";
            studio.mode = "recipes";
            studio.hexOpen = false;
            studio.pairingOpen = false;
            studio.pairingPreview = "recommended";
            scroll.width = 780;
            scroll.height = 780;
            scroll.scrollToTop();
            wait(10);
        }
        function flush() {
            // An identical retry after a failed write waits for the store reload.
            for (let turn = 0; turn < 6 && config.savingSettings; turn++) {
                if (config.pendingOptions) store.finishSave();
                wait(0);
            }
        }
        function focusControl(name) {
            const control = findChild(appearance, name);
            verify(control !== null, name + " exists");
            control.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            return control;
        }
        function test_palette_exact_swatch_and_save_transaction() {
            const picker = createTemporaryObject(palettePickerComponent, root);
            verify(picker !== null);
            picker.suggestions = [{accent:"#226688", tint:"#DDB0EA"}, {accent:"#934358", tint:"#F5CEDB"}];
            const apply = findChild(picker, "paletteApply");
            const swatch = findChild(picker, "paletteAccentSwatch");
            verify(apply.enabled);
            picker.selectedIndex = 1;
            compare(String(swatch.color).toUpperCase(), "#934358");
            picker.selectedIndex = 0;
            compare(String(swatch.color).toUpperCase(), "#226688");
            waitForRendering(picker);
            mousePress(apply, apply.width / 2, apply.height / 2);
            picker.selectedIndex = 1;
            mouseRelease(apply, apply.width / 2, apply.height / 2);
            compare(store.writeCount, 0, "a changed candidate invalidates the held action");
            picker.selectedIndex = 0;
            verify(picker.applySuggestion());
            verify(picker.saving);
            verify(apply.enabled && !picker.canApply, "busy control retains its focus target");
            compare(picker.message, "추천 색 저장 중…");
            verify(!picker.applySuggestion());
            store.failSave();
            tryCompare(picker, "saving", false);
            verify(picker.message.includes("저장하지 못했습니다"));
            verify(picker.applySuggestion());
            flush();
            tryCompare(picker, "saving", false);
            compare(picker.message, "추천 색을 저장했습니다.");
            compare(config.customAccent, "#226688");
            compare(config.customTint, "#DDB0EA");
            picker.visible = false;
            verify(!picker.applySuggestion());
        }
        function test_palette_permission_loss_cannot_revive_press() {
            const picker = createTemporaryObject(palettePickerComponent, root);
            verify(picker !== null);
            picker.suggestions = [{accent:"#226688", tint:"#DDB0EA"}];
            const apply = findChild(picker, "paletteApply");
            verify(picker.canApply);
            waitForRendering(picker);
            mousePress(apply, apply.width / 2, apply.height / 2);
            verify(picker.pressedSuggestion !== null);
            config.settingsWritable = false;
            verify(picker.invalidatedPress || picker.pressedSuggestion === null);
            config.settingsWritable = true;
            mouseRelease(apply, apply.width / 2, apply.height / 2);
            compare(store.writeCount, 0);
            verify(picker.applySuggestion());
            flush();
            compare(config.customAccent, "#226688");
        }
        function test_palette_disabled_request_and_navigation() {
            const picker = createTemporaryObject(palettePickerComponent, root);
            verify(picker !== null);
            picker.suggestions = [{accent:"#226688", tint:"#DDB0EA"},{accent:"#934358", tint:"#F5CEDB"}];
            picker.enabled = false;
            verify(!picker.presentationActive);
            verify(!picker.applySuggestion());
            verify(!picker.moveSelection(1));
            picker.request(false);
            compare(picker.suggestions.length,2);
            picker.enabled = true;
            verify(picker.moveSelection(1));
            compare(picker.selectedIndex,1);
        }
        function test_save_status_and_text_scale() {
            const chip = findChild(appearance, "saveStatusChip");
            const selector = findChild(appearance, "textScaleSelector");
            verify(selector !== null);
            verify(config.setOption("textScale", 1.3));
            verify(chip.visible);
            compare(config.savingSettings, true);
            flush();
            compare(config.saveStatus, "applied");
            compare(config.typeScale.body, 21);
            compare(config.typeScale.family, "NanumSquareRound");
            compare(selector.current, 1.3);
            verify(config.setOption("material", "paper"));
            store.failSave();
            compare(config.saveStatus, "failed");
        }
        function test_manual_undo_target_and_slider_coalescing() {
            verify(config.applyThemeRecipe("soda-glass"));
            flush();
            verify(config.setOption("glossStrength", 21));
            compare(config.themeUndoLabel, "소다 유리");
            verify(findChild(studio, "undoTheme").Accessible.name.indexOf("소다 유리") >= 0);
            verify(config.setOption("glossStrength", 22));
            flush();
            verify(config.undoThemeChange());
            flush();
            compare(config.activeThemeRecipe, "soda-glass");
            const previousDecoration = config.decoration;
            verify(config.setOption("material", "paper"));
            verify(config.setOption("decoration", "hearts"));
            flush();
            verify(config.undoThemeChange());
            flush();
            compare(config.material, "paper");
            compare(config.decoration, previousDecoration);
        }
        function test_recipe_ui_keeps_pending_preview_and_private_choices() {
            config.applyOptions(config.normalized({memo: "개인 메모", widgetEnabled: ["memo", "tasks"], islandWidth: 420,
                tasks: [{id: "kept", text: "테마를 바꿔도 남길 할 일", done: false}], calendarWeekStart: "sunday", mediaSeekStep: 25,
                appearanceMode: "dark", reducedMotion: true, animationsEnabled: false, motionStrength: 0}));
            verify(config.isDark, "real source/dark-palettes.json is loaded through the fixture");
            const card = focusControl("themeRecipe_grape-jelly");
            keyClick(Qt.Key_Space);
            compare(config.material, "milk");
            compare(config.editingOptions.material, "jelly");
            compare(findChild(studio, "liveThemePreview").sampleTheme.material, "jelly");
            compare(config.activeThemeRecipe, "grape-jelly");
            flush();
            compare(config.material, "jelly");
            compare(config.memo, "개인 메모");
            compare(config.widgetEnabled.join(","), "memo,tasks");
            compare(config.tasks[0].text, "테마를 바꿔도 남길 할 일");
            compare(config.calendarWeekStart, "sunday");
            compare(config.mediaSeekStep, 25);
            compare(config.islandWidth, 420);
            compare(config.appearanceMode, "dark");
            compare(config.reducedMotion, true);
            compare(config.motionStrength, 0);
            compare(card.chosen, true);
        }
        function test_material_motion_pair_preview_and_explicit_apply() {
            config.applyOptions(config.normalized({material:"jelly", motionDessert:"mochi",
                motionBase:"fluent", speed:0.7, motionStrength:0.4, motionDistance:8,
                motionOverrides:{stretch:1.5}, reducedMotion:true, animationsEnabled:false}));
            studio.pairingOpen = false;
            const toggle = focusControl("themeMotionPairToggle");
            keyClick(Qt.Key_Space);
            tryCompare(studio, "pairingOpen", true);
            const sample = findChild(studio,"liveThemePreview").sampleTheme;
            const specimen = focusControl("themeMotionPairSpecimen");
            compare(studio.motionPair.dessert,"jelly");
            compare(sample.motionDessert,"jelly");
            compare(sample.motionBase,"fluent");
            verify(sample.reducedMotion);
            verify(!sample.motionEnabled);
            verify(specimen.height >= 48);
            keyClick(Qt.Key_Space);
            compare(store.writeCount,0);
            studio.pairingPreview = "current";
            compare(sample.motionDessert,"mochi");
            studio.pairingPreview = "recommended";
            compare(sample.motionDessert,"jelly");
            const apply = focusControl("themeMotionPairApply");
            keyClick(Qt.Key_Space);
            compare(config.motionDessert,"mochi");
            compare(config.editingOptions.motionDessert,"jelly");
            compare(studio.pairPending,true);
            store.failSave();
            tryCompare(studio,"pairPending",false);
            compare(config.editingOptions.motionDessert,"mochi");
            // The failed cache must reload before another explicit save.
            // Keep the action disabled during recovery, then retry the same selection.
            tryVerify(() => !config.savingSettings && apply.enabled, 1000);
            apply.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            flush();
            compare(config.motionDessert,"jelly");
            compare(config.material,"jelly");
            compare(config.motionBase,"fluent");
            compare(config.speed,0.7);
            compare(config.motionStrength,0.4);
            compare(config.motionDistance,8);
            compare(config.motionOverrides.stretch,1.5);
            verify(config.reducedMotion);
            verify(!config.animationsEnabled);
            verify(!apply.enabled);
            studio.pairingOpen = false;
            verify(!sample.motionEnabled);
        }
        function test_motion_pair_uses_live_press_recipe_without_saving() {
            config.applyOptions(config.normalized({material:"jelly", motionDessert:"sorbet",
                motionBase:"house", animationsEnabled:true, reducedMotion:false,
                motionStrength:1, motionDistance:12, pressResponse:"squish"}));
            studio.pairingOpen = true;
            studio.pairingPreview = "current";
            const specimen = focusControl("themeMotionPairSpecimen");
            const face = specimen.background;
            const size = Qt.size(specimen.width, specimen.height);
            verify(face.animatePress);
            // A control hidden in the collapsed reveal keeps its pull suppressed until a
            // fresh contact, so the live recipe amount is measured while pressed.
            mousePress(specimen);
            tryVerify(() => face.effectivePressure > 0.1);
            const sorbetAmount = face.responseAmount;
            verify(sorbetAmount > 0);
            mouseRelease(specimen);
            tryVerify(() => face.effectivePressure < 0.05);
            studio.pairingPreview = "recommended";
            mousePress(specimen);
            tryVerify(() => face.effectivePressure > 0.1);
            tryVerify(() => face.responseAmount > sorbetAmount);
            mouseRelease(specimen);
            compare(Qt.size(specimen.width, specimen.height), size);
            compare(store.writeCount,0);
            compare(config.motionDessert,"sorbet");
            config.applyOptions(config.normalized({material:"jelly",motionDessert:"sorbet",
                animationsEnabled:true,reducedMotion:true}));
            tryCompare(face,"animatePress",false);
            compare(face.responseScaleX,1);
            compare(face.responseScaleY,1);
            studio.pairingOpen = false;
        }
        function test_pair_recommends_control_override_without_changing_recipe() {
            studio.pairingOpen = true;
            verify(config.applyThemeRecipe("custard-pudding"));
            flush();
            compare(config.motionDessert,"marshmallow");
            compare(studio.motionPair.dessert,"pudding");
            verify(config.setSurfaceMaterial("control","honey"));
            flush();
            compare(studio.motionPair.material,"honey");
            compare(studio.motionPair.dessert,"caramel");
            compare(config.motionDessert,"marshmallow");
            studio.pairingOpen = false;
        }
        function test_material_motion_pair_preserves_local_sound_preference() {
            config.applyOptions(config.normalized({material:"jelly",motionDessert:"mochi",
                animationsEnabled:false,reducedMotion:true,timerCompletionSound:true}));
            studio.pairingOpen = true;
            verify(studio.applyMotionPair());
            flush();
            compare(config.motionDessert,"jelly");
            compare(config.timerCompletionSound,true);
            verify(config.reducedMotion);
            verify(!config.animationsEnabled);
            verify(config.applyThemeRecipe("cloud-marshmallow"));
            flush();
            compare(config.motionDessert,"jelly");
            compare(config.timerCompletionSound,true);
            compare(config.material,"marshmallow");
            compare(studio.motionPair.dessert,"marshmallow");
            const surface = createTemporaryObject(specimenComponent,root,{
                effectLayersOverride:["sugar"],effectStrengthOverride:100,
                textureOverride:100,glossOverride:0});
            verify(surface !== null);
            verify(waitForRendering(surface));
            wait(30);
            const combined = grabImage(surface);
            fuzzyCompare(combined.pixel(130,75),config.surfaceColor(false),0.005);
            surface.effectStrengthOverride = 0;
            tryVerify(() => !grabImage(surface).equals(combined),1000);
            fuzzyCompare(grabImage(surface).pixel(130,75),config.surfaceColor(false),0.005);
        }
        function test_recipe_failure_reverts_preview_and_can_retry() {
            config.applyThemeRecipe("soda-glass");
            compare(config.activeThemeRecipe, "soda-glass");
            store.failSave();
            compare(config.material, "milk");
            compare(config.activeThemeRecipe, "");
            compare(findChild(studio, "liveThemePreview").sampleTheme.material, "milk");
            verify(config.applyThemeRecipe("soda-glass"));
            flush();
            compare(config.material, "glass");
        }
        function test_all_recipes_render_in_both_modes_data() {
            const rows = [];
            for (const mode of ["light", "dark"])
                for (const recipe of Catalog.recipes)
                    rows.push({tag: mode + "_" + recipe.id, mode: mode, recipe: recipe});
            return rows;
        }
        function test_all_recipes_render_in_both_modes(data) {
            config.applyOptions(config.normalized(Object.assign({appearanceMode: data.mode, animationsEnabled: false}, data.recipe.settings)));
            compare(config.isDark, data.mode === "dark");
            const surface = createTemporaryObject(specimenComponent, root);
            verify(surface !== null);
            verify(waitForRendering(surface));
            const image = grabImage(surface);
            fuzzyCompare(image.pixel(130, 75), config.surfaceColor(false), 0.005,
                         "the text area keeps the exact contrast-safe base colour");
            const preview = findChild(studio, "liveThemePreview");
            compare(preview.sampleTheme.material, data.recipe.settings.material);
            const previewColor = preview.sampleTheme.surfaceColor(false);
            const base = config.surfaceColor(false);
            // The controlled specimen stage can show glass translucency while
            // the production no-blur surface above stays opaque and readable.
            const alpha = Catalog.isTranslucent(data.recipe.settings.material)
                && !config.reduceTransparency && !config.highContrast
                ? Catalog.surfaceOpacity(config.editingOptions) : 1;
            fuzzyCompare(previewColor, Qt.rgba(base.r, base.g, base.b, alpha), 0.005);
        }
        function test_finishes_change_pixels_without_changing_text_background() {
            config.applyOptions(config.normalized({animationsEnabled: false, glossStrength: 100, textureStrength: 100, decoration: "none"}));
            const surface = createTemporaryObject(specimenComponent, root, {color: "#F5D8E3", radius: 28});
            const images = [];
            for (const material of ["milk", "pudding", "glass", "jelly", "marshmallow", "porcelain", "paper",
                                    "honey", "sorbet", "knit", "sticker", "pearl"]) {
                surface.materialOverride = material;
                verify(waitForRendering(surface));
                wait(20);
                const current = grabImage(surface);
                fuzzyCompare(current.pixel(130, 75), "#F5D8E3", 0.005);
                for (const previous of images) verify(!current.equals(previous), material + " has its own visible finish");
                images.push(current);
            }
            surface.preserveContentColor = true;
            verify(waitForRendering(surface));
            verify(grabImage(surface).equals(images[0]), "explicit solid fills suppress all finish paint");
        }
        function test_crystal_finish_quality_and_strength_keep_the_centre_clear() {
            for (const dark of [false,true]) {
                config.applyOptions(config.normalized({appearanceMode:dark?"dark":"light",
                    animationsEnabled:false,graphicsQuality:"balanced"}));
                const baseColor = dark ? "#403047" : "#EAC7D6";
                const surface = createTemporaryObject(specimenComponent,root,{
                    width:420,color:baseColor,materialOverride:"milk",decorationOverride:"none",
                    effectLayersOverride:["sugar"],effectStrengthOverride:0,
                    glossOverride:0,textureOverride:0});
                verify(surface !== null);
                verify(waitForRendering(surface));
                wait(30);
                const plain = grabImage(surface);
                surface.effectStrengthOverride = 100;
                tryVerify(() => !grabImage(surface).equals(plain),1000);
                const balanced = grabImage(surface);
                fuzzyCompare(balanced.pixel(210,75),baseColor,0.005);
                for (let i=0;i<3;i++) {
                    wait(25);
                    verify(grabImage(surface).equals(balanced),"static crystal positions");
                }
                config.applyOptions({graphicsQuality:"detail"});
                tryVerify(() => !grabImage(surface).equals(balanced),1000);
                fuzzyCompare(grabImage(surface).pixel(210,75),baseColor,0.005);
                surface.effectStrengthOverride = 0;
                tryVerify(() => grabImage(surface).equals(plain),1000);
                surface.materialOverride = "sorbet";
                surface.textureOverride = 100;
                tryVerify(() => !grabImage(surface).equals(plain),1000);
                fuzzyCompare(grabImage(surface).pixel(210,75),baseColor,0.005);
                surface.textureOverride = 0;
                tryVerify(() => grabImage(surface).equals(plain),1000);
                surface.destroy();
                wait(0);
            }
        }
        function test_marshmallow_diffuse_volume_data() {
            return [
                {tag: "light_panel", tone: "#c7b4bb", width: 260, height: 150, radius: 28},
                {tag: "dark_panel", tone: "#554555", width: 260, height: 150, radius: 28},
                {tag: "light_control", tone: "#c7b4bb", width: 64, height: 48, radius: 24},
                {tag: "dark_control", tone: "#554555", width: 64, height: 48, radius: 24}
            ];
        }
        function test_marshmallow_diffuse_volume(data) {
            const surface = createTemporaryObject(specimenComponent, root, {
                width: data.width, height: data.height, radius: data.radius, color: data.tone,
                materialOverride: "marshmallow", decorationOverride: "none", effectLayersOverride: [],
                glossOverride: 0, textureOverride: 0
            });
            verify(surface !== null);
            verify(waitForRendering(surface));
            const x = Math.floor(data.width / 2), y = Math.floor(data.height / 2);
            const baseline = grabImage(surface);
            function luma(tone) { return tone.r * 0.2126 + tone.g * 0.7152 + tone.b * 0.0722; }
            fuzzyCompare(baseline.pixel(x, 3), surface.color, 0.005);
            fuzzyCompare(baseline.pixel(x, y), surface.color, 0.005);

            // The matte recipe must have a padded lip with zero gloss.
            surface.textureOverride = 72;
            tryVerify(() => luma(grabImage(surface).pixel(x, 3)) > luma(surface.color) + 0.01, 1000,
                      "diffuse upper rim is lit without gloss");
            const matte = grabImage(surface);
            verify(luma(matte.pixel(x, data.height - 4)) < luma(surface.color) - 0.01,
                   "the lower rim has directional occlusion");
            fuzzyCompare(matte.pixel(x, y), surface.color, 0.005);

            // Gloss is independent of grain; both at zero restore the plain fill.
            surface.textureOverride = 0;
            surface.glossOverride = 100;
            tryVerify(() => luma(grabImage(surface).pixel(x, 3)) > luma(surface.color) + 0.01
                      && Qt.colorEqual(grabImage(surface).pixel(x, data.height - 4), surface.color), 1000,
                      "gloss-only finish lights the upper edge without grain shading");
            fuzzyCompare(grabImage(surface).pixel(x, y), surface.color, 0.005);
            surface.glossOverride = 0;
            tryVerify(() => grabImage(surface).equals(baseline), 1000,
                      "zero strengths clear the cached finish");

            surface.glossOverride = 24;
            surface.textureOverride = 72;
            tryVerify(() => !grabImage(surface).equals(baseline), 1000);
            surface.preserveContentColor = true;
            tryVerify(() => grabImage(surface).equals(baseline), 1000,
                      "semantic solid fills still suppress the finish");
        }
        function test_quality_changes_edge_density_without_affecting_the_centre() {
            config.applyOptions(config.normalized({animationsEnabled:false,graphicsQuality:"balanced"}));
            const surface = createTemporaryObject(specimenComponent,root,{
                width:420,height:150,radius:24,color:"#EAC7D6",
                materialOverride:"knit",decorationOverride:"none",
                effectLayersOverride:["stitches"],effectStrengthOverride:100,
                glossOverride:0,textureOverride:100});
            verify(surface !== null);
            verify(waitForRendering(surface));
            wait(50);
            const finish = findChild(surface,"materialFinish");
            verify(finish !== null && finish.visible);
            const balanced = grabImage(surface);
            fuzzyCompare(balanced.pixel(210,75),"#EAC7D6",0.005);
            config.applyOptions({graphicsQuality:"detail"});
            tryCompare(finish,"detailed",true);
            tryVerify(() => !grabImage(surface).equals(balanced),1000);
            fuzzyCompare(grabImage(surface).pixel(210,75),"#EAC7D6",0.005);
            config.applyOptions({graphicsQuality:"balanced"});
            tryCompare(finish,"detailed",false);
            tryVerify(() => grabImage(surface).equals(balanced),1000);
            surface.textureOverride = 0;
            surface.effectStrengthOverride = 0;
            tryVerify(() => !grabImage(surface).equals(balanced),1000);
            fuzzyCompare(grabImage(surface).pixel(210,75),"#EAC7D6",0.005);
        }
        function test_disabled_finish_channels_clear_cached_pixels_independently() {
            config.applyOptions(config.normalized({animationsEnabled:false,graphicsQuality:"balanced"}));
            const surface = createTemporaryObject(specimenComponent,root,{
                color:"#EAC7D6",materialOverride:"milk",decorationOverride:"none",
                effectLayersOverride:[],effectStrengthOverride:0,
                decorationStrengthOverride:0,glossOverride:0,textureOverride:0});
            verify(surface !== null);
            verify(waitForRendering(surface));
            wait(30);
            const plain = grabImage(surface);
            // A real painted finish is disabled again while the Canvas remains visible.
            surface.materialOverride = "marshmallow";
            surface.textureOverride = 100;
            tryVerify(() => !grabImage(surface).equals(plain),1000);
            surface.textureOverride = 0;
            tryVerify(() => grabImage(surface).equals(plain),1000);
            // Ornament-only rendering doesn't need the material centre erase pass.
            surface.decorationOverride = "pearls";
            surface.decorationStrengthOverride = 100;
            tryVerify(() => !grabImage(surface).equals(plain),1000);
            const ornaments = grabImage(surface);
            surface.effectLayersOverride = ["sugar"];
            surface.effectStrengthOverride = 100;
            tryVerify(() => !grabImage(surface).equals(ornaments),1000);
            surface.effectStrengthOverride = 0;
            tryVerify(() => grabImage(surface).equals(ornaments),1000);
            surface.decorationStrengthOverride = 0;
            tryVerify(() => grabImage(surface).equals(plain),1000);
            fuzzyCompare(grabImage(surface).pixel(130,75),"#EAC7D6",0.005);
        }
        function test_every_topping_changes_the_edge_and_can_be_removed() {
            const surface = createTemporaryObject(specimenComponent, root, {
                materialOverride: "jelly", decorationStrengthOverride: 100, decorationOverride: "none"});
            verify(waitForRendering(surface));
            tryVerify(() => !Qt.colorEqual(grabImage(surface).pixel(5, 75), surface.color), 1000,
                      "the jelly rim is painted before capturing the undecorated baseline");
            const plain = grabImage(surface);
            const images = [];
            for (const decoration of ["sparkles", "pearls", "sprinkles", "hearts", "bows", "flowers", "moons", "cherries", "paws"]) {
                surface.decorationOverride = decoration;
                verify(waitForRendering(surface));
                wait(20);
                const current = grabImage(surface);
                verify(!current.equals(plain), decoration + " is visibly painted");
                for (const previous of images) verify(!current.equals(previous), decoration + " is distinct");
                images.push(current);
                fuzzyCompare(current.pixel(130, 75), config.surfaceColor(false), 0.005);
            }
            surface.decorationStrengthOverride = 0;
            verify(waitForRendering(surface));
            tryVerify(() => grabImage(surface).equals(plain), 1000, "turning toppings off clears their cached paint");
        }
        function test_no_blur_fallback_and_strong_button_states() {
            for (const mode of ["light", "dark"]) {
                config.applyOptions(config.normalized(Object.assign({appearanceMode: mode, animationsEnabled: false}, Catalog.recipe("soda-glass"))));
                compare(config.usesBackdropBlur, true);
                compare(config.surfaceColor(false).a, 1);
                fuzzyCompare(config.surfaceColor(true).a, 0.90, 0.005);
                const button = createTemporaryObject(strongComponent, root);
                verify(button !== null);
                mouseMove(button, button.width / 2, button.height / 2);
                verify(waitForRendering(button));
                compare(button.background.color, config.berry);
                compare(button.background.foreground, config.paper);
                mousePress(button, button.width / 2, button.height / 2);
                compare(button.background.color, config.pressedStrong);
                verify(!Qt.colorEqual(config.pressedStrong, config.berry));
                mouseRelease(button, button.width / 2, button.height / 2);
                button.forceActiveFocus(Qt.TabFocusReason);
                keyPress(Qt.Key_Space);
                compare(button.background.color, config.pressedStrong);
                compare(button.background.preserveContentColor, true);
                keyRelease(Qt.Key_Space);
                verify(button.width >= 48 && button.height >= 48);
            }
        }
        function test_critical_notification_stays_visible_with_roundest_theme() {
            config.applyOptions(config.normalized(Object.assign({animationsEnabled: false}, Catalog.recipe("cloud-marshmallow"))));
            const toast = createTemporaryObject(toastComponent, root);
            verify(toast !== null);
            verify(waitForRendering(toast));
            const stripe = findChild(toast, "criticalNotificationStripe");
            verify(stripe.visible);
            verify(stripe.height >= 12 && stripe.height <= toast.height);
        }
        function test_mixed_axes_roundtrip_through_named_profile_and_json() {
            config.applyThemeRecipe("custard-pudding"); flush();
            studio.mode = "mix";
            focusControl("material_glass"); keyClick(Qt.Key_Space);
            focusControl("decoration_hearts"); keyClick(Qt.Key_Space);
            config.setOptions({surfaceRoundness: 18, glossStrength: 95, textureStrength: 35, decorationStrength: 75, shadowStrength: 20});
            flush();
            compare(config.material, "glass");
            compare(config.decoration, "hearts");
            compare(config.activeThemeRecipe, "");
            verify(config.saveProfile("푸딩빛 하트 유리")); flush();
            const exported = config.exportCustomization();
            verify(!Object.prototype.hasOwnProperty.call(JSON.parse(exported).settings, "memo"));
            config.applyThemeRecipe("confetti-paper"); flush();
            config.applyProfile("푸딩빛 하트 유리"); flush();
            compare(config.surfaceRoundness, 18);
            compare(config.glossStrength, 95);
            compare(config.decoration, "hearts");
            config.applyThemeRecipe("soda-glass"); flush();
            verify(config.importCustomization(exported)); flush();
            compare(config.textureStrength, 35);
            compare(config.decorationStrength, 75);
            compare(config.shadowStrength, 20);
        }
        function test_press_color_chooser_and_sample() {
            studio.mode = "mix";
            const chooser = findChild(appearance, "pressColorMode");
            const autoColor = config.pressedStrong.toString();
            chooser.chosen("custom");
            flush();
            const swatch = focusControl("themePressSwatch_바다");
            keyClick(Qt.Key_Space);
            flush();
            compare(config.customPressColor, "#3978BA");
            verify(!Qt.colorEqual(config.pressedStrong, autoColor));
            const sample = focusControl("pressColorSample");
            keyPress(Qt.Key_Space);
            compare(sample.background.color, config.pressedStrong);
            compare(findChild(sample, "pressRippleRing").border.color, config.pressRippleColor);
            keyRelease(Qt.Key_Space);
            studio.hexOpen = true;
            const field = focusControl("customPressColorField");
            field.text = "#abc123";
            keyClick(Qt.Key_Return);
            flush();
            compare(config.customPressColor, "#ABC123");
            chooser.chosen("auto");
            flush();
            compare(config.pressedStrong.toString(), autoColor);
        }
        function test_custom_color_draft_validation_apply_and_external_resync() {
            studio.mode = "mix";
            const raw = findChild(appearance, "customAccentField");
            verify(!raw.visible);
            const swatch = focusControl("themeAccentSwatch_장미");
            const toggle = focusControl("themeHexToggle");
            verify(swatch.mapToItem(studio, 0, 0).y < toggle.mapToItem(studio, 0, 0).y);
            keyClick(Qt.Key_Space);
            const accent = focusControl("customAccentField");
            verify(accent.visible && accent.activeFocus);
            accent.text = "#123";
            const apply = findChild(appearance, "applyCustomColors");
            compare(apply.enabled, false);
            compare(store.writeCount, 0);
            accent.text = "#226688";
            const tint = focusControl("customTintField");
            tint.text = "#b9e9ef";
            focusControl("applyCustomColors");
            compare(accent.text, "#226688", "changing focus does not discard an unsaved draft");
            keyClick(Qt.Key_Space);
            compare(config.customColorsEnabled, false);
            compare(config.editingOptions.customColorsEnabled, true);
            flush();
            compare(config.customAccent, "#226688");
            compare(config.customTint, "#B9E9EF");
            config.applyThemeRecipe("strawberry-pudding"); flush();
            compare(accent.text, config.customAccent);
            compare(tint.text, config.customTint);
            accent.text = "#112233";
            tint.text = "#eeddcc";
            studio.applyColors();
            store.failSave();
            compare(accent.text, config.customAccent);
            compare(tint.text, config.customTint);
        }
        function test_narrow_keyboard_scroll_reaches_every_recipe_and_mixer_action() {
            scroll.width = 300;
            scroll.height = 240;
            studio.galleryLimit = Catalog.recipes.length;
            wait(20);
            for (const recipe of Catalog.recipes) {
                const card = focusControl("themeRecipe_" + recipe.id);
                const point = card.mapToItem(scroll, 0, 0);
                verify(card.width >= 48 && card.height >= 48);
                verify(point.x >= -1 && point.x + card.width <= scroll.width + 1, "card fits narrow viewport");
                verify(point.y >= -1 && point.y + card.height <= scroll.height + 1, "keyboard reveals recipe");
            }
            studio.mode = "mix";
            wait(20);
            focusControl("effect_prism");
            keyClick(Qt.Key_Space);
            focusControl("themeHexToggle");
            keyClick(Qt.Key_Space);
            for (const name of ["customAccentField", "applyCustomColors", "material_marshmallow", "decoration_sprinkles",
                                "effect_prism", "effectStrengthSlider", "surfaceMaterial_panel", "surfaceMaterial_control", "shadowStrengthSlider"]) {
                const control = focusControl(name);
                const point = control.mapToItem(scroll, 0, 0);
                verify(point.x >= -1 && point.x + control.width <= scroll.width + 1, name + " fits narrow viewport");
                verify(point.y >= -1 && point.y + control.height <= scroll.height + 1, name + " is keyboard reachable");
            }
            keyClick(Qt.Key_Right);
            compare(config.editingOptions.shadowStrength, 60);
            flush();
            compare(config.shadowStrength, 60);
        }
    }
}
