// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/ThemeCatalog.js" as Catalog

Item {
    id: root
    width: 840
    height: 840
    Component {
        id: workspaceComponent
        Item {
            width: 820
            height: 820
            property alias theme: config
            property alias appearance: appearance
            property alias viewport: viewport
            Shell.Config { id: config }
            Shell.FocusScrollView {
                id: viewport
                width: 800
                height: 800
                Shell.AppearanceSettings {
                    id: appearance
                    width: viewport.availableWidth
                    theme: config
                }
            }
        }
    }
    Component {
        id: additionalStudio
        Shell.ThemeStudio { width: 760; visible: false }
    }
    Component {
        id: surfaceComponent
        Shell.MaterialSurface { x: 20; y: 20; z: 100; width: 260; height: 150; color: "#F5D8E3"; radius: 28 }
    }
    Component {
        id: buttonComponent
        Shell.TouchButton { x: 20; y: 20; z: 100; width: 200; text: "말랑한 버튼" }
    }
    TestCase {
        id: test
        name: "PlayfulThemeLab"
        when: windowShown
        property var workspace
        property var config
        property var studio
        property var store
        property var specimens: []
        QtWarningPolicy { id: warningPolicy }
        function init() {
            failOnWarning(warningPolicy.unexpected);
            workspace = createTemporaryObject(workspaceComponent, root);
            verify(workspace !== null);
            config = workspace.theme;
            studio = findChild(workspace.appearance, "themeStudio");
            store = findChild(config, "settingsStore");
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({appearanceMode: "light", animationsEnabled: false, reducedMotion: true}));
            store.writeCount = 0;
            specimens = [];
            wait(10);
        }
        function test_mix_samples_load_once_on_first_visit() {
            compare(studio.mode, "recipes");
            compare(findChild(studio, "customAccentField"), null);
            compare(findChild(studio, "themeColorMode"), null);
            compare(findChild(studio, "shadowStrengthSlider"), null);
            compare(findChild(studio, "materialSample_milk"), null);
            compare(findChild(studio, "decorationSample"), null);
            compare(findChild(studio, "effect_prism"), null);
            compare(findChild(studio, "surfaceMaterial_panel"), null);
            studio.mode = "mix";
            const milk = findChild(studio, "materialSample_milk");
            const decoration = findChild(studio, "decorationSample");
            verify(!!milk && !!decoration);
            verify(!!findChild(studio, "effect_prism"));
            verify(!!findChild(studio, "surfaceMaterial_panel"));
            compare(findChild(studio, "roleOpticsRole"), null);
            compare(findChild(studio, "themeLightColorPreview"), null);
            const field = control("customAccentField");
            compare(field.text, config.customAccent);
            field.text = "#123abc";
            studio.mode = "recipes";
            studio.mode = "mix";
            compare(control("customAccentField").text, "#123abc");
            compare(findChild(studio, "materialSample_milk"), milk);
            compare(findChild(studio, "decorationSample"), decoration);
            compare(store.writeCount, 0);
        }
        function test_gallery_builds_materials_at_the_viewport_without_reflow() {
            const viewport = workspace.viewport;
            viewport.height = 320;
            const last = control("themeRecipe_cocoa-marshmallow");
            const preview = control("recipeSpecimen_cocoa-marshmallow");
            tryVerify(() => last.mapToItem(viewport, 0, 0).y > viewport.height);
            verify(!!findChild(control("liveThemePreview"), "previewPanel"));
            compare(findChild(preview, "previewPanel"), null);
            const height = workspace.appearance.implicitHeight;
            last.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => last.mapToItem(viewport, 0, last.height).y <= viewport.height + 1);
            verify(!!findChild(preview, "previewPanel"));
            verify(!!findChild(preview, "previewDock"));
            compare(workspace.appearance.implicitHeight, height);
            viewport.scrollToTop();
            tryCompare(viewport.flickable, "contentY", viewport.flickable.originY);
            tryVerify(() => !findChild(preview, "previewPanel"));
            viewport.flickable.contentY = last.mapToItem(viewport.flickable.contentItem, 0, 0).y - 40;
            verify(!!findChild(preview, "previewPanel"));
            compare(workspace.appearance.implicitHeight, height);
            compare(store.writeCount, 0);
        }
        function test_optional_sections_start_empty_and_follow_selection() {
            compare(findChild(workspace.appearance, "settingsRecovery").item, null);
            compare(findChild(studio, "themeDraftBoard"), null);
            compare(findChild(studio, "recipeMaterialTarget_dock"), null);
            activate("recipeScope_material");
            verify(control("recipeMaterialTarget_dock").visible);
            activate("themeDraftStart");
            tryCompare(control("themeDraftDiscard"), "activeFocus", true);
            activate("themeDraftDiscard");
            tryCompare(control("themeDraftStart"), "activeFocus", true);
            compare(store.writeCount, 0);
        }
        function test_controls_and_inset_tiles_follow_custom_roundness() {
            config.applyOptions(config.normalized({surfaceRoundness: 22,
                surfaceRadii: {control: 9}, animationsEnabled: false}));
            compare(control("themeDraftStart").curve, 9);
            compare(control("recipeScope_material").curve, 9);
            compare(control("recipeFilter_all").background.radius, 9);
            compare(control("themeRecipe_custard-pudding").background.radius, 22);
            const tabs = control("customizationSections");
            compare(tabs.background.radius, 22);
            compare(tabs.itemAt(0).background.radius, 18);
            studio.mode = "mix";
            compare(control("themeColorMode").itemAt(0).background.radius, 18);
            tryCompare(control("material_milk").background, "radius", 22);
            compare(control("materialSample_milk").radius, 10);
            compare(control("effect_prism").background.radius, 22);
            compare(control("effect_prism").sampleRadius, 14);
            compare(control("toggleRoleOptics").curve, 9);
            compare(control("surfaceMaterial_panel").background.radius, 9);
        }
        function cleanup() {
            // The separately captured specimens reference workspace's Config.
            // Dispose of them before QtTest tears down that temporary workspace.
            for (const item of specimens) item.destroy();
            specimens = [];
            wait(0);
        }
        function specimen(component, properties) {
            const item = createTemporaryObject(component, root, properties);
            verify(item !== null);
            specimens.push(item);
            return item;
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
        function activate(name) {
            const item = control(name);
            verify(item.width >= 48 && item.height >= 48, name + " has a touch target");
            item.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            keyClick(Qt.Key_Space);
            return item;
        }
        function test_readability_backdrop_comparison_is_staged_lazy_and_policy_safe() {
            config.applyOptions(config.normalized({appearanceMode:"light",material:"porcelain",
                surfaceMaterials:{panel:"glass",dock:"translucent",control:"glass",widget:"glass"},
                opacityPercent:82,animationsEnabled:false,reducedMotion:true}));
            verify(studio.beginRecipeDraft());
            verify(studio.editOption("opacityPercent",96));
            const toggle=control("themeReadabilityToggle");
            activate(toggle.objectName);
            const loader=control("themeCompareSpecimensLoader");
            compare(loader.item,null);
            activate("themeCompareSpecimens");
            tryVerify(() => loader.item !== null);
            const day=control("themeCompareSpecimen_light");
            const night=control("themeCompareSpecimen_dark");
            function revealSpecimen() {
                day.forceActiveFocus(Qt.TabFocusReason);
                tryVerify(() => {
                    const origin = day.mapToItem(workspace.viewport,0,0);
                    return origin.y >= 0 && origin.y + day.height <= workspace.viewport.height;
                });
                Qt.callLater(() => day.Window.window.update());
                verify(waitForRendering(day));
            }
            function pixelAt(image,item,x,y) {
                // QtTest's nested-item capture does not follow this viewport's
                // scrolling correctly. Read the actual scene coordinates.
                const point = item.mapToItem(root,x,y);
                return image.pixel(Math.round(point.x),Math.round(point.y));
            }
            const panel=findChild(day,"previewPanel"), dock=findChild(day,"previewDock");
            compare(day.dark,false);
            compare(night.dark,true);
            compare(panel.color.a,1);
            const selector=control("themeCompareBackdrop");
            selector.chooseIndex(1);
            compare(day.backdropSample,"black");
            fuzzyCompare(panel.color.a,0.84,0.005);
            fuzzyCompare(dock.color.a,0.84,0.005);
            compare(findChild(day,"previewControl").color.a,1);
            compare(findChild(day,"previewWidget").color.a,1);
            revealSpecimen();
            const black=grabImage(root);
            fuzzyCompare(pixelAt(black,day,day.width-20,day.height-10),"#000000",0.005);
            const blackPanel = pixelAt(black,panel,panel.width/2,panel.height/2);
            selector.chooseIndex(2);
            compare(day.backdropSample,"white");
            revealSpecimen();
            const white=grabImage(root);
            fuzzyCompare(pixelAt(white,day,day.width-20,day.height-10),"#ffffff",0.005);
            verify(!Qt.colorEqual(pixelAt(white,panel,panel.width/2,panel.height/2),blackPanel));
            compare(config.opacityPercent,82);
            compare(config.appearanceMode,"light");
            compare(store.writeCount,0);
            config.applyOptions(config.normalized(Object.assign({},config.currentOptions(),{reduceTransparency:true})));
            compare(panel.color.a,1);
            compare(dock.color.a,1);
            activate("themeCompareSpecimens");
            tryCompare(loader,"item",null);
            compare(store.writeCount,0);
        }
        function test_disclosures_use_separate_effect_track_and_static_reduced_geometry() {
            config.applyOptions(config.normalized({animationsEnabled: true,
                reducedMotion: false, motionDistance: 12, motionStrength: 1, fades: true, speed: 0.5}));
            studio.mode = "mix";
            const panel = control("themeColorComparisonReveal");
            studio.colorComparisonOpen = true;
            tryVerify(() => panel.transition.running && panel.visible);
            verify(panel.enabled);
            verify(panel.effectOpacity >= 0 && panel.effectOpacity <= 1);
            tryCompare(panel.transition, "running", false, 3000);
            compare(panel.effectOpacity, 1);
            studio.colorComparisonOpen = false;
            verify(!panel.enabled);
            studio.colorComparisonOpen = true;
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: true, fades: true}));
            tryCompare(panel.transition, "running", false);
            compare(panel.progress, 1);
            compare(panel.transition.poseScale, 1);
            compare(panel.transition.poseY, 0);
            studio.colorComparisonOpen = false;
            compare(panel.progress, 0);
            verify(!panel.enabled);
        }
        function test_hidden_material_defers_paint_and_refreshes_latest_state() {
            const surface = specimen(surfaceComponent, {
                theme: config, materialOverride: "pudding", effectLayersOverride: ["prism"],
                effectStrengthOverride: 100});
            verify(waitForRendering(surface));
            const finish = surface.finishRaster;
            tryCompare(finish, "paintDirty", false, 1000);
            const original = grabImage(surface);
            const cached = finish.rasterSize;
            surface.visible = false;
            surface.width = 300;
            surface.effectLayersOverride = ["bubbles"];
            surface.materialOverride = "jelly";
            wait(100);
            compare(finish.rasterSize, cached);
            verify(finish.paintDirty);
            surface.width = 260;
            surface.visible = true;
            tryCompare(finish, "paintDirty", false, 1000);
            tryVerify(() => !grabImage(surface).equals(original), 1000);
            compare(finish.rasterSize.width, 260);
        }
        function test_effects_are_distinct_composable_and_clear_cached_paint() {
            const surface = specimen(surfaceComponent, {
                theme: config, materialOverride: "milk", decorationOverride: "none",
                effectLayersOverride: [], effectStrengthOverride: 100});
            verify(waitForRendering(surface));
            wait(400);
            const plain = grabImage(surface);
            const images = [];
            for (const effect of ["prism", "aurora", "sugar", "bubbles", "stitches", "foil"]) {
                surface.effectLayersOverride = [effect];
                let painted;
                tryVerify(() => {
                    painted = grabImage(surface);
                    return !painted.equals(plain) && images.every(previous => !painted.equals(previous));
                }, 1000, effect + " has its own visible pattern");
                fuzzyCompare(painted.pixel(130, 75), "#F5D8E3", 0.005, "effects leave the text bed untouched");
                images.push(painted);
            }
            surface.effectLayersOverride = ["prism", "bubbles"];
            tryVerify(() => {
                const layered = grabImage(surface);
                return !layered.equals(images[0]) && !layered.equals(images[3]);
            }, 1000, "both selected layers are visible");
            surface.effectStrengthOverride = 0;
            tryVerify(() => grabImage(surface).equals(plain), 1000, "zero strength removes all effect pixels");
            surface.effectStrengthOverride = 100;
            surface.effectLayersOverride = [];
            tryVerify(() => grabImage(surface).equals(plain), 1000, "removing layers also removes their cached paint");
        }
        function test_roles_resolve_independently_and_keep_solid_fallbacks() {
            config.applyOptions(config.normalized({material: "pudding", surfaceMaterials: {
                panel: "glass", dock: "jelly", widget: "knit", control: "sticker"}}));
            compare(config.usesBackdropBlur, true);
            const expected = {panel: "glass", dock: "jelly", widget: "knit", control: "sticker"};
            for (const role of Object.keys(expected)) {
                const surface = specimen(surfaceComponent, {theme: config, surfaceRole: role});
                compare(surface.finish, expected[role]);
                compare(config.surfaceColor(false, role).a, 1);
            }
            fuzzyCompare(config.surfaceColor(true, "panel").a, 0.90, 0.005);
            compare(config.surfaceColor(true, "dock").a, 1);
            const forced = specimen(surfaceComponent, {
                theme: config, surfaceRole: "widget", materialOverride: "honey"});
            compare(forced.finish, "honey");
            verify(config.setSurfaceMaterial("panel", "inherit"));
            verify(config.setSurfaceMaterial("dock", "glass"));
            flush();
            compare(config.usesBackdropBlur, true, "an independently glass dock starts blur monitoring");
            compare(config.surfaceColor(true, "panel").a, 1);
            fuzzyCompare(config.surfaceColor(true, "dock").a, 0.90, 0.005);
            verify(config.setSurfaceMaterial("dock", "inherit"));
            flush();
            compare(config.usesBackdropBlur, false);
        }
        function test_native_acrylic_preserves_legacy_colors_and_opaque_fallback() {
            for (const material of ["glass", "translucent", "milk"]) {
                config.applyOptions(config.normalized({material: material}));
                const fallback = config.backdropColor(false, "panel");
                compare(fallback, config.surfaceColor(false, "panel"));
                compare(fallback.a, 1);
                const native = config.backdropColor(true, "panel");
                if (material === "milk") compare(native.a, 1);
                else {
                    verify(native.a >= 0.82 - 0.005 && native.a <= 0.84 + 0.005);
                    fuzzyCompare(config.surfaceColor(true, "panel").a, 0.90, 0.005);
                }
            }
            config.applyOptions(config.normalized({material: "glass", reduceTransparency: true}));
            for (const role of ["panel", "dock", "widget", "control"])
                compare(config.backdropColor(true, role).a, 1);
        }
        function test_blur_status_tracks_native_availability_without_changing_fallback_copy() {
            config.applyOptions(config.normalized({material: "glass"}));
            studio.mode = "mix";
            const status = control("themeBlurStatus");
            compare(status.text, "배경 흐림 미지원 · 불투명 표시");
            studio.blurAvailable = true;
            compare(status.text, "배경 흐림 활성 · 아크릴·유리 지원");
            studio.blurAvailable = false;
            compare(status.text, "배경 흐림 미지원 · 불투명 표시");
        }
        function test_role_curvature_stage_preview_apply_and_reset_preserve_other_axes() {
            config.applyOptions(config.normalized({surfaceRoundness:24,animationsEnabled:false,
                reducedMotion:true,material:"porcelain",surfaceOptics:{control:{glossStrength:0}},
                surfaceMaterials:{dock:"jelly"}}));
            const initial=config.currentOptions();
            studio.mode="mix";
            verify(studio.beginRecipeDraft());
            activate("toggleRoleOptics");
            const roleSelector=control("roleOpticsRole");
            roleSelector.chooseIndex(3);
            activate("inheritRoleRadius");
            const slider=control("surfaceRadius_controlSlider");
            slider.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Home);
            compare(studio.detailOptions.surfaceRadii.control,8);
            compare(config.surfaceRadii.control,-1);
            compare(config.surfaceRoundness,24);
            compare(store.writeCount,0);
            const preview=control("themeDraftPreview");
            const previewControl = findChild(preview, "previewControl");
            compare(previewControl.radius, 8);
            compare(findChild(preview,"previewPanel").radius,14);
            // Home alone matches the inherited preview. Prove the draft is
            // actually wired to the specimen before applying the minimum.
            keyClick(slider.mirrored ? Qt.Key_Left : Qt.Key_Right);
            const nextRadius = slider.from + slider.stepSize;
            compare(studio.detailOptions.surfaceRadii.control, nextRadius);
            compare(previewControl.radius, nextRadius);
            compare(config.surfaceRadii.control, -1);
            compare(store.writeCount, 0);
            keyClick(Qt.Key_Home);
            compare(studio.detailOptions.surfaceRadii.control, slider.from);
            compare(previewControl.radius, slider.from);
            compare(store.writeCount, 0);
            const explicit=specimen(buttonComponent,{theme:config,curve:12});
            compare(explicit.curve,12);
            verify(studio.applyRecipeDraft()); flush();
            compare(config.surfaceRadii.control,8);
            compare(config.surfaceMaterials.dock,"jelly");
            compare(config.surfaceOptics.control.glossStrength,0);
            compare(config.surfaceRoundness,24);
            const live=specimen(buttonComponent,{theme:config});
            compare(live.curve,8);
            compare(explicit.curve,12);
            verify(waitForRendering(live));
            const before=grabImage(live);
            config.setOption("surfaceRoundness",36); flush();
            compare(live.curve,8);
            compare(explicit.curve,12);
            activate("resetRoleRadii"); flush();
            compare(config.surfaceRadii.control,-1);
            compare(live.curve,12); // Retain the acrylic concentric default on inheritance.
            compare(explicit.curve,12);
            verify(waitForRendering(live));
            verify(!grabImage(live).equals(before));
            compare(config.surfaceMaterials.dock,initial.surfaceMaterials.dock);
            compare(config.surfaceOptics.control.glossStrength,initial.surfaceOptics.control.glossStrength);
        }
        function test_role_selectors_update_the_live_preview_with_keyboard_input() {
            studio.mode = "mix";
            workspace.viewport.width = 300;
            workspace.viewport.height = 240;
            wait(20);
            const panel = control("surfaceMaterial_panel");
            panel.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            const point = panel.mapToItem(workspace.viewport, 0, 0);
            verify(panel.width >= 48 && panel.height >= 48);
            verify(point.x >= 0 && point.x + panel.width <= 301);
            verify(point.y >= 0 && point.y + panel.height <= 241);
            keyClick(Qt.Key_Space);
            tryCompare(panel.popup, "visible", true);
            verify(panel.popup.height <= 300);
            keyClick(Qt.Key_End);
            keyClick(Qt.Key_Return);
            compare(config.editingOptions.surfaceMaterials.panel, "pearl");
            compare(config.surfaceMaterials.panel, "inherit");
            const preview = control("liveThemePreview");
            compare(findChild(preview, "previewPanel").finish, "pearl");
            flush();
            compare(config.surfaceMaterials.panel, "pearl");
            const dock = control("surfaceMaterial_dock");
            dock.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            keyClick(Qt.Key_Space);
            tryCompare(dock.popup, "visible", true);
            keyClick(Qt.Key_Home);
            for (let i = 0; i < 5; i++) keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Return);
            compare(config.editingOptions.surfaceMaterials.dock, "glass");
            flush();
            compare(findChild(preview, "previewDock").finish, "glass");
        }
        function test_effect_controls_limit_two_and_allow_replacement() {
            studio.mode = "mix";
            // The mix grid lays out once it becomes visible.
            tryVerify(() => control("effect_prism").width >= 48, 1000);
            activate("effect_prism");
            activate("effect_sugar");
            compare(config.editingOptions.effectLayers.join(","), "prism,sugar");
            compare(control("effect_foil").enabled, false, "a third effect is visibly unavailable");
            activate("effect_prism");
            compare(control("effect_foil").enabled, true);
            activate("effect_foil");
            compare(config.editingOptions.effectLayers.join(","), "sugar,foil");
            flush();
            compare(config.effectLayers.join(","), "sugar,foil");
        }
        function test_favorite_is_separate_from_recipe_selection_and_private_to_exports() {
            const initialMaterial = config.material;
            const favorite = control("favoriteTheme_custard-pudding");
            favorite.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            mouseClick(favorite, favorite.width / 2, favorite.height / 2);
            compare(config.editingOptions.favoriteThemes.join(","), "custard-pudding");
            compare(config.editingOptions.material, initialMaterial);
            compare(config.activeThemeRecipe, "");
            flush();
            studio.recipeFilter = "favorites";
            wait(20);
            compare(studio.filteredRecipes.length, 1);
            compare(studio.filteredRecipes[0].id, "custard-pudding");
            activate("themeRecipe_custard-pudding");
            flush();
            compare(config.material, "pudding");
            compare(config.favoriteThemes.join(","), "custard-pudding");
            const backup = JSON.parse(config.exportCustomization());
            verify(!Object.prototype.hasOwnProperty.call(backup.settings, "favoriteThemes"));
            activate("favoriteTheme_custard-pudding");
            flush();
            compare(studio.filteredRecipes.length, 0);
            verify(control("recipeFilter_favorites").activeFocus, "removing the focused card keeps keyboard focus in the gallery");
        }
        function test_recipe_return_and_keypad_enter_keep_selection_and_favorite_separate() {
            const chosen = control("themeRecipe_custard-pudding");
            const mark = findChild(chosen, "recipeSelectionMark");
            const favorite = control("favoriteTheme_custard-pudding");
            verify(mark && !mark.visible);
            favorite.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(config.editingOptions.favoriteThemes.join(","), "custard-pudding");
            compare(config.activeThemeRecipe, "");
            flush();
            chosen.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Enter, Qt.KeypadModifier);
            flush();
            compare(config.activeThemeRecipe, "custard-pudding");
            verify(mark.visible);
            favorite.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Enter, Qt.KeypadModifier);
            flush();
            compare(config.favoriteThemes.length, 0);
            compare(config.activeThemeRecipe, "custard-pudding");
            verify(mark.visible);
        }
        function test_scoped_recipe_preview_apply_and_undo() {
            config.applyOptions(config.normalized({appearanceMode: "dark", reducedMotion: true,
                animationsEnabled: false, material: "porcelain", colorMode: "custom",
                customAccent: "#426B80", customTint: "#D7D4EA", customPressColor: "#123456",
                pressColorMode: "custom", surfaceMaterials: {panel: "inherit", dock: "paper", widget: "knit", control: "honey"},
                motionDessert: "mochi", memo: "개인 메모", graphicsQuality: "simple"}));
            const before = config.editingOptions;
            const original = control("themeRecipe_custard-pudding");
            const live = control("liveThemePreview");
            verify(waitForRendering(live));
            const beforeImage = grabImage(live);
            activate("recipeScope_material");
            compare(studio.recipeScope, "material");
            compare(store.writeCount, 0, "switching scope is not a write");
            compare(control("themeRecipe_custard-pudding"), original);
            const preview = control("recipeSpecimen_custard-pudding");
            compare(preview.sampleTheme.material, "pudding");
            compare(preview.sampleTheme.materialForRole("panel"), "pudding");
            compare(preview.sampleTheme.graphicsQuality, "simple");
            compare(preview.values.customAccent, before.customAccent);
            activate("themeRecipe_custard-pudding");
            compare(config.editingOptions.material, "pudding");
            compare(config.editingOptions.surfaceMaterials.panel, "inherit");
            compare(config.editingOptions.customPressColor, "#123456");
            compare(config.editingOptions.motionDessert, "mochi");
            flush();
            compare(config.material, "pudding");
            fuzzyCompare(live.sampleTheme.paper, preview.sampleTheme.paper, 0.005);
            // surfaceColor() returns a colour string; fuzzyCompare only handles numbers and QColor.
            compare(Qt.color(live.sampleTheme.surfaceColor(false)).toString(),
                    Qt.color(preview.sampleTheme.surfaceColor(false)).toString());
            verify(waitForRendering(live));
            verify(!grabImage(live).equals(beforeImage), "changing material alters the rendered specimen");
            const writes = store.writeCount;
            activate("themeRecipe_custard-pudding");
            compare(store.writeCount, writes, "reapplying an identical ingredient does not write");
            verify(config.undoThemeChange());
            flush();
            compare(config.material, before.material);
            compare(config.customAccent, before.customAccent);
            compare(config.memo, "개인 메모");
            compare(config.surfaceMaterials.control, "honey");
            // A target role changes just that role, never the material recipe's
            // global gloss, opacity, texture, or other roles.
            activate("recipeMaterialTarget_dock");
            compare(studio.recipeTarget, "dock");
            const beforeRole = config.editingOptions;
            const rolePreview = control("recipeSpecimen_grape-jelly");
            compare(rolePreview.sampleTheme.materialForRole("dock"), "jelly");
            compare(rolePreview.sampleTheme.materialForRole("panel"), "porcelain");
            activate("themeRecipe_grape-jelly");
            flush();
            compare(config.surfaceMaterials.dock, "jelly");
            compare(config.surfaceMaterials.panel, "inherit");
            compare(config.material, beforeRole.material);
            compare(config.glossStrength, beforeRole.glossStrength);
            compare(config.opacityPercent, beforeRole.opacityPercent);
            compare(config.textureStrength, beforeRole.textureStrength);
            verify(config.undoThemeChange());
            flush();
            compare(config.surfaceMaterials.dock, "paper");
        }
        function test_recipe_subscopes_keep_other_material_and_finish_ingredients() {
            config.applyOptions(config.normalized({material:"porcelain", glossStrength:11,
                textureStrength:23, opacityPercent:77, decoration:"hearts", decorationStrength:19,
                effectLayers:["foil"], effectStrength:22, shadowStrength:13,
                reducedMotion:true, animationsEnabled:false,
                surfaceMaterials:{panel:"inherit",dock:"paper",widget:"knit",control:"honey"}}));
            const before = config.editingOptions;
            activate("recipeScope_material");
            activate("recipeMaterialTarget_dock");
            activate("recipeSubscope_gloss");
            compare(studio.recipeTarget, "global");
            compare(studio.recipeParentScope, "material");
            verify(control("recipeMaterialTargets").visible);
            const specimen = control("recipeSpecimen_custard-pudding");
            compare(specimen.values.material, before.material);
            compare(specimen.values.glossStrength, 64);
            compare(specimen.values.textureStrength, before.textureStrength);
            activate("themeRecipe_custard-pudding");
            flush();
            compare(config.glossStrength, 64);
            compare(config.material, before.material);
            compare(config.surfaceMaterials.dock, "paper");
            compare(config.opacityPercent, before.opacityPercent);
            activate("recipeScope_finish");
            activate("recipeSubscope_shadow");
            activate("themeRecipe_custard-pudding");
            flush();
            compare(config.shadowStrength, 66);
            compare(config.decoration, before.decoration);
            compare(config.decorationStrength, before.decorationStrength);
            compare(config.effectLayers.join(","), "foil");
            compare(config.effectStrength, before.effectStrength);
        }
        function test_role_optical_recipe_targets_stage_and_apply_one_channel() {
            config.applyOptions(config.normalized({glossStrength:11,textureStrength:23,material:"pudding",
                surfaceOptics:{dock:{textureStrength:77},widget:{glossStrength:15}}}));
            activate("recipeScope_material");
            activate("recipeMaterialTarget_dock");
            activate("recipeSubscope_gloss");
            compare(studio.recipeTarget,"global");
            activate("recipeMaterialTarget_control");
            compare(studio.recipeTarget,"control");
            const specimen = control("recipeSpecimen_custard-pudding");
            compare(specimen.values.glossStrength,11);
            compare(specimen.values.surfaceOptics.control.glossStrength,64);
            compare(specimen.values.surfaceOptics.dock.textureStrength,77);
            compare(specimen.values.surfaceOptics.widget.glossStrength,15);
            const card = control("themeRecipe_custard-pudding");
            compare(findChild(card,"recipeIngredientSummary").text,"버튼 · 광택 64%");
            activate("themeDraftStart");
            activate("themeRecipe_custard-pudding");
            compare(config.surfaceOptics.control.glossStrength,-1);
            compare(studio.recipeOptions.surfaceOptics.control.glossStrength,64);
            compare(store.writeCount,0);
            verify(studio.applyRecipeDraft()); flush();
            compare(config.surfaceOptics.control.glossStrength,64);
            compare(config.surfaceOptics.control.textureStrength,-1);
            compare(config.glossStrength,11);
            compare(config.surfaceOptics.dock.textureStrength,77);
            compare(config.surfaceOptics.widget.glossStrength,15);
            compare(store.writeCount,1);
            verify(config.undoThemeChange()); flush();
            compare(config.surfaceOptics.control.glossStrength,-1);
            compare(config.surfaceOptics.widget.glossStrength,15);
            activate("recipeScope_material");
            compare(studio.recipeTarget,"dock");
        }
        function test_partial_card_describes_real_patch_and_wraps_large_type() {
            config.applyOptions(config.normalized({textScale:1.3, highContrast:true,
                reducedMotion:true,animationsEnabled:false,glossStrength:11}));
            workspace.viewport.width = 390;
            workspace.appearance.width = workspace.viewport.availableWidth;
            const card = control("themeRecipe_custard-pudding");
            const detail = findChild(card,"recipeIngredientSummary");
            const title = findChild(card,"recipeTitle");
            const favorite = control("favoriteTheme_custard-pudding");
            verify(detail && title);
            verify(!detail.visible);
            activate("recipeScope_material");
            activate("recipeSubscope_gloss");
            compare(control("themeRecipe_custard-pudding"),card);
            compare(detail.text,"광택 64%");
            verify(detail.visible);
            compare(control("recipeSpecimen_custard-pudding").values.glossStrength,64);
            compare(config.glossStrength,11);
            compare(store.writeCount,0);
            activate("recipeScope_finish");
            verify(detail.text.includes("그림자 66%"));
            verify(detail.text.includes("효과 없음"));
            wait(20);
            verify(detail.height + 1 >= detail.contentHeight);
            const edge = detail.mapToItem(card,detail.width,detail.height);
            verify(edge.y <= card.height + 1);
            const favoriteOrigin = favorite.mapToItem(card,0,0);
            verify(edge.x <= favoriteOrigin.x + 1);
            verify(favorite.width >= 48 && favorite.height >= 48);
            // Scope controls can leave the card below the clipped viewport.
            // Reveal it through the same keyboard focus path before readback.
            card.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => {
                const origin = card.mapToItem(workspace.viewport,0,0);
                return origin.y >= 0 && origin.y + card.height <= workspace.viewport.height;
            });
            Qt.callLater(() => card.Window.window.update());
            verify(waitForRendering(card));
            const shot = grabImage(card);
            verify(shot.width > 0 && shot.height > 0);
            activate("recipeScope_all");
            verify(!detail.visible);
            compare(store.writeCount,0);
        }
        function test_recipe_draft_is_atomic_and_retained_after_write_failure() {
            config.applyOptions(config.normalized({material:"porcelain", motionDessert:"mochi",
                reducedMotion:true, animationsEnabled:false, memo:"보존", surfaceMaterials:{panel:"inherit",dock:"paper",widget:"knit",control:"honey"}}));
            activate("themeDraftStart");
            verify(studio.recipeDraft !== null);
            activate("recipeScope_color");
            activate("themeRecipe_custard-pudding");
            activate("recipeScope_material");
            activate("recipeMaterialTarget_dock");
            activate("themeRecipe_grape-jelly");
            compare(store.writeCount, 0);
            compare(config.material, "porcelain");
            compare(config.surfaceMaterials.dock, "paper");
            const sample = control("themeDraftPreview");
            compare(sample.sampleTheme.materialForRole("dock"), "jelly");
            compare(sample.sampleTheme.materialForRole("panel"), "porcelain");
            control("themeDraftDiscard").forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            const rendered = grabImage(sample);
            verify(rendered.width > 0 && rendered.height > 0);
            // The draft shares neither private data nor unrelated role edits.
            config.setSurfaceMaterial("widget","pearl"); flush();
            compare(sample.sampleTheme.materialForRole("widget"), "pearl");
            compare(studio.recipeDraftPlan.conflicts.length, 0);
            config.setSurfaceMaterial("dock","glass"); flush();
            verify(studio.recipeDraftPlan.conflicts.length > 0);
            verify(!control("themeDraftApply").enabled);
            activate("themeDraftRebase");
            compare(studio.recipeDraftPlan.conflicts.length, 0);
            const writes = store.writeCount;
            activate("themeDraftApply");
            compare(store.writeCount, writes + 1);
            verify(studio.draftApplying !== null);
            store.failSave();
            verify(studio.recipeDraft !== null);
            compare(studio.draftApplying, null);
            compare(config.surfaceMaterials.dock, "glass");
            tryVerify(() => control("themeDraftApply").enabled);
            activate("themeDraftApply");
            flush();
            compare(studio.recipeDraft, null);
            compare(config.surfaceMaterials.dock, "jelly");
            compare(config.surfaceMaterials.widget, "pearl");
            compare(config.material, "porcelain");
            compare(config.motionDessert, "mochi");
            compare(config.memo, "보존");
            verify(config.undoThemeChange()); flush();
            compare(config.surfaceMaterials.dock, "glass");
            compare(config.surfaceMaterials.widget, "pearl");
        }
        function test_save_unapplied_composition_as_profile_and_retry_failure() {
            config.applyOptions(config.normalized({material:"porcelain", glossStrength:45, motionDessert:"mochi",
                memo:"개인", animationsEnabled:false,reducedMotion:true,
                surfaceMaterials:{panel:"inherit",dock:"paper",widget:"knit",control:"honey"}}));
            verify(studio.beginRecipeDraft());
            verify(studio.editOption("glossStrength",17));
            verify(studio.editRole("dock","jelly"));
            config.setSurfaceMaterial("widget","pearl"); flush();
            const draft = studio.recipeDraft;
            const history = studio.draftUndoStack.length;
            activate("saveThemeCombination");
            studio.saveLookSource = "draft";
            const field = control("inlineProfileName");
            field.text = "조합 보관";
            const writes = store.writeCount;
            activate("saveInlineProfile");
            compare(store.writeCount,writes+1);
            compare(studio.pendingLookName,"조합 보관");
            compare(config.glossStrength,45);
            store.failSave();
            compare(studio.pendingLookName,"");
            compare(field.text,"조합 보관");
            verify(studio.saveOpen);
            compare(studio.recipeDraft,draft);
            tryVerify(() => control("saveInlineProfile").enabled);
            activate("saveInlineProfile"); flush();
            compare(config.customProfiles.length,1);
            compare(config.customProfiles[0].settings.glossStrength,17);
            compare(config.customProfiles[0].settings.surfaceMaterials.dock,"jelly");
            compare(config.customProfiles[0].settings.surfaceMaterials.widget,"pearl");
            verify(!Object.prototype.hasOwnProperty.call(config.customProfiles[0].settings,"memo"));
            compare(config.glossStrength,45);
            compare(config.surfaceMaterials.dock,"paper");
            compare(studio.recipeDraft,draft);
            compare(studio.draftUndoStack.length,history);
            compare(field.text,"");
            verify(!studio.saveOpen);
            config.setOption("glossStrength",22); flush();
            verify(studio.recipeDraftPlan.conflicts.length > 0);
            verify(!config.saveProfile("충돌",true));
            compare(config.customProfiles.length,1);
            verify(studio.discardRecipeDraft());
            verify(config.applyProfile("조합 보관")); flush();
            compare(config.glossStrength,17);
            compare(config.surfaceMaterials.dock,"jelly");
            compare(config.memo,"개인");
            compare(config.motionDessert,"mochi");
            verify(config.reducedMotion);
        }
        function test_motion_pair_uses_staged_control_role_and_current_motion_policy() {
            config.applyOptions(config.normalized({material:"porcelain",motionDessert:"mochi",
                motionBase:"fluent",speed:0.7,motionStrength:0,motionDistance:8,
                motionOverrides:{stretch:1.5},reducedMotion:true,animationsEnabled:false,
                fades:false,pressResponse:"tilt"}));
            studio.pairingOpen = true;
            compare(studio.motionPair.material,"porcelain");
            verify(studio.beginRecipeDraft());
            verify(studio.editRole("control","jelly"));
            const sample = control("themeDraftPreview").sampleTheme;
            const specimen = control("themeMotionPairSpecimen");
            compare(studio.motionPair.material,"jelly");
            compare(studio.motionPair.dessert,"jelly");
            compare(specimen.theme,sample);
            compare(sample.materialForRole("control"),"jelly");
            compare(sample.motionBase,"fluent");
            compare(sample.motionDessert,"jelly");
            fuzzyCompare(sample.speed,0.7,0.001);
            compare(sample.motionStrength,0);
            compare(sample.motionDistance,8);
            compare(sample.motionOverrides.stretch,1.5);
            verify(sample.reducedMotion);
            verify(!sample.motionEnabled);
            verify(!sample.fades);
            compare(sample.pressResponse,"tilt");
            studio.pairingPreview = "current";
            compare(sample.motionDessert,"mochi");
            studio.pairingPreview = "recommended";
            verify(waitForRendering(specimen));
            const shot = grabImage(specimen);
            verify(shot.width > 0 && shot.height > 0);
            verify(!control("themeMotionPairApply").enabled);
            verify(!studio.applyMotionPair());
            compare(store.writeCount,0);
            compare(config.motionDessert,"mochi");
            compare(config.material,"porcelain");
            verify(studio.discardRecipeDraft());
            compare(studio.motionPair.material,"porcelain");
            verify(studio.beginRecipeDraft());
            verify(studio.editRole("control","jelly"));
            verify(studio.applyRecipeDraft()); flush();
            compare(config.surfaceMaterials.control,"jelly");
            compare(config.motionDessert,"mochi");
            verify(studio.applyMotionPair()); flush();
            compare(config.motionDessert,"jelly");
            compare(config.motionBase,"fluent");
            verify(config.reducedMotion);
            compare(store.writeCount,2);
        }
        function test_draft_manual_recipe_history_and_conflict_resolution_share_one_transaction() {
            config.applyOptions(config.normalized({material:"porcelain",customAccent:"#426B80",
                animationsEnabled:false,reducedMotion:true,memo:"개인"}));
            activate("themeDraftStart");
            activate("recipeScope_material");
            activate("themeRecipe_grape-jelly");
            studio.mode = "mix";
            verify(control("themeDraftBoard").visible);
            tryVerify(() => control("material_pudding").width >= 48, 1000);
            activate("material_pudding");
            activate("effect_prism");
            verify(studio.editOption("surfaceRadius",34));
            verify(studio.editRole("dock","paper"));
            verify(studio.editAppearance({colorMode:"accent",customAccent:"#AABBCC"}));
            compare(store.writeCount,0);
            compare(config.material,"porcelain");
            compare(control("themeDraftPreview").sampleTheme.material,"pudding");
            compare(control("themeDraftPreview").sampleTheme.materialForRole("dock"),"paper");
            compare(studio.detailOptions.effectLayers.includes("prism"),true);
            activate("themeDraftUndo");
            compare(studio.detailOptions.customAccent,"#426B80");
            activate("themeDraftRedo");
            compare(studio.detailOptions.customAccent,"#AABBCC");
            config.setSurfaceMaterial("dock","glass"); flush();
            verify(studio.recipeDraftPlan.conflicts.includes("surface:dock"));
            activate("themeDraftKeepCurrent");
            compare(studio.recipeDraftPlan.conflicts.length,0);
            compare(studio.detailOptions.surfaceMaterials.dock,"glass");
            compare(studio.detailOptions.material,"pudding");
            compare(studio.draftUndoStack.length,0);
            const writes = store.writeCount;
            activate("themeDraftApply"); flush();
            compare(store.writeCount,writes+1);
            compare(config.material,"pudding");
            compare(config.surfaceMaterials.dock,"glass");
            compare(config.surfaceRoundness,34);
            compare(config.customAccent,"#AABBCC");
            compare(config.memo,"개인");
            compare(studio.recipeDraft,null);
        }
        function test_shared_draft_survives_an_editor_and_commits_after_it_is_destroyed() {
            const first = specimen(additionalStudio,{theme:config});
            verify(first.beginRecipeDraft());
            verify(first.editOption("glossStrength",15));
            verify(first.editRole("dock","jelly"));
            compare(studio.recipeDraft,first.recipeDraft);
            compare(studio.draftUndoStack.length,2);
            compare(store.writeCount,0);
            first.destroy();
            specimens = specimens.filter(item => item !== first);
            wait(0);
            const reopened = specimen(additionalStudio,{theme:config});
            compare(reopened.detailOptions.glossStrength,15);
            compare(reopened.detailOptions.surfaceMaterials.dock,"jelly");
            verify(reopened.stepDraft(false));
            compare(studio.detailOptions.surfaceMaterials.dock,"inherit");
            verify(reopened.stepDraft(true));
            verify(reopened.applyRecipeDraft());
            compare(store.writeCount,1);
            verify(studio.draftApplying !== null);
            reopened.destroy();
            specimens = specimens.filter(item => item !== reopened);
            wait(0);
            store.failSave();
            verify(studio.recipeDraft !== null);
            compare(studio.draftApplying,null);
            compare(studio.detailOptions.glossStrength,15);
            tryVerify(() => !config.savingSettings);
            verify(studio.applyRecipeDraft());
            flush();
            compare(studio.recipeDraft,null);
            compare(config.glossStrength,15);
            compare(config.surfaceMaterials.dock,"jelly");
            verify(!Object.prototype.hasOwnProperty.call(config.editingOptions,"themeComposition"));
        }
        function test_review_can_remove_one_group_without_losing_other_changes() {
            activate("themeDraftStart");
            verify(studio.editOption("glossStrength",15));
            verify(studio.editRole("dock","jelly"));
            verify(studio.editOption("surfaceRadius",34));
            activate("themeDraftReviewToggle");
            compare(studio.draftReview.length,3);
            activate("themeDraftReset_surface:dock");
            compare(studio.draftReview.length,2);
            compare(studio.detailOptions.surfaceMaterials.dock,"inherit");
            compare(studio.detailOptions.glossStrength,15);
            compare(studio.detailOptions.surfaceRoundness,34);
            compare(store.writeCount,0);
            activate("themeDraftUndo");
            compare(studio.detailOptions.surfaceMaterials.dock,"jelly");
            activate("themeDraftApply");
            flush();
            compare(config.surfaceMaterials.dock,"jelly");
            compare(config.glossStrength,15);
        }
        function test_recipe_draft_cancel_never_writes() {
            activate("themeDraftStart");
            activate("themeRecipe_custard-pudding");
            verify(studio.recipeDraftPlan.count > 0);
            activate("themeDraftDiscard");
            compare(studio.recipeDraft, null);
            compare(store.writeCount, 0);
            compare(config.material, "milk");
        }
        function test_unrelated_edits_keep_recipe_cards_in_place() {
            const original = control("themeRecipe_custard-pudding");
            config.setOption("memo", "메모 편집"); flush();
            compare(control("themeRecipe_custard-pudding"), original);
            config.setOption("glossStrength", 95); flush();
            compare(control("themeRecipe_custard-pudding"), original);
            config.toggleFavoriteTheme("custard-pudding"); flush();
            compare(control("themeRecipe_custard-pudding"), original);
        }
        function test_recipe_search_composes_with_filters_and_preserves_settings() {
            const field = control("themeRecipeSearch");
            activate("moreThemes");
            compare(studio.displayedRecipes.length, 16);
            field.forceActiveFocus(Qt.TabFocusReason);
            field.text = "푸딩";
            compare(studio.galleryLimit, 8);
            compare(studio.filteredRecipes.map(entry => entry.id), ["custard-pudding", "strawberry-pudding", "matcha-mousse"]);
            compare(control("themeGalleryCount").text, "검색 결과 3개");
            field.text = "하트 푸딩";
            compare(studio.filteredRecipes.map(entry => entry.id), ["strawberry-pudding"]);
            compare(config.activeThemeRecipe, "");
            compare(store.writeCount, 0, "search does not change settings");
            studio.recipeFilter = "cozy";
            compare(studio.filteredRecipes.length, 0);
            verify(control("themeGalleryEmpty").text.includes("검색한 테마가 없습니다"));
            studio.recipeFilter = "all";
            activate("favoriteTheme_strawberry-pudding");
            flush();
            studio.recipeFilter = "favorites";
            compare(studio.filteredRecipes.map(entry => entry.id), ["strawberry-pudding"]);
            field.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            compare(field.text, "");
            verify(field.activeFocus);
            compare(studio.filteredRecipes.length, 1);
            field.text = "없는 테마";
            const clear = control("themeRecipeSearchClear");
            verify(clear.visible);
            activate("themeRecipeSearchClear");
            compare(field.text, "");
            verify(field.activeFocus);
            compare(studio.filteredRecipes.length, 1);
            studio.recipeFilter = "all";
            compare(studio.displayedRecipes.length, 8);
            compare(config.activeThemeRecipe, "");
        }
        function test_gallery_filters_and_more_keep_the_gallery_bounded() {
            compare(studio.filteredRecipes.length, Catalog.recipes.length);
            compare(studio.displayedRecipes.length, 8);
            const more = control("moreThemes");
            more.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            keyClick(Qt.Key_Space);
            compare(studio.displayedRecipes.length, 16);
            studio.recipeFilter = "cozy";
            wait(20);
            verify(studio.filteredRecipes.length > 0 && studio.filteredRecipes.length < Catalog.recipes.length);
            for (const recipe of studio.filteredRecipes) compare(recipe.category, "cozy");
            compare(studio.galleryLimit, 8);
            studio.recipeFilter = "favorites";
            wait(20);
            compare(studio.displayedRecipes.length, 0);
        }
        function test_signature_gallery_is_accessible_and_preserves_personal_settings() {
            config.applyOptions(config.normalized({appearanceMode:"dark", highContrast:true,
                reducedMotion:true, animationsEnabled:false, memo:"개인 메모", motionDessert:"mochi"}));
            activate("recipeFilter_signature");
            compare(studio.filteredRecipes.length, 4);
            const preview = control("recipeSpecimen_vanilla-souffle");
            compare(preview.values.decoration, "none");
            compare(preview.values.effectLayers.length, 0);
            compare(preview.values.material, "marshmallow");
            verify(preview.sampleTheme.highContrast);
            verify(waitForRendering(preview));
            activate("favoriteTheme_vanilla-souffle");
            flush();
            verify(config.favoriteThemes.includes("vanilla-souffle"));
            activate("themeRecipe_vanilla-souffle");
            flush();
            compare(config.activeThemeRecipe, "vanilla-souffle");
            compare(config.material, "marshmallow");
            compare(config.motionDessert, "mochi");
            compare(config.memo, "개인 메모");
            verify(config.highContrast);
            verify(config.reducedMotion);
        }
        function test_shuffle_preserves_private_choices_and_kept_colors() {
            config.applyOptions(config.normalized({flavour: "Mint", customColorsEnabled: true,
                customAccent: "#126755", customTint: "#B9F1DB", memo: "나만의 메모", pinnedApps: ["my.app"],
                widgetEnabled: ["memo", "calendar", "tasks"], tasks: [{id: "keep-me", text: "저장할 할 일", done: true}],
                calendarWeekStart: "monday", tasksShowCompleted: false, mediaArtworkMode: "off", mediaSeekStep: 30,
                islandWidth: 420, appearanceMode: "dark", fontChoice: "system",
                pressResponse: "tilt", reducedMotion: true, animationsEnabled: false}));
            activate("shuffleThemeKeepColors");
            verify(config.canUndoTheme);
            compare(config.editingOptions.flavour, "Mint");
            compare(config.editingOptions.customAccent, "#126755");
            compare(config.editingOptions.customTint, "#B9F1DB");
            compare(config.editingOptions.customColorsEnabled, true);
            flush();
            compare(config.memo, "나만의 메모");
            compare(config.pinnedApps[0], "my.app");
            compare(config.widgetEnabled.join(","), "memo,calendar,tasks");
            compare(config.tasks[0].text, "저장할 할 일");
            compare(config.tasks[0].done, true);
            compare(config.calendarWeekStart, "monday");
            compare(config.tasksShowCompleted, false);
            compare(config.mediaArtworkMode, "off");
            compare(config.mediaSeekStep, 30);
            compare(config.islandWidth, 420);
            compare(config.appearanceMode, "dark");
            compare(config.fontChoice, "system");
            compare(config.pressResponse, "tilt");
            compare(config.reducedMotion, true);
            compare(config.animationsEnabled, false);
        }
        function test_failed_new_recipe_keeps_last_durable_undo() {
            config.applyThemeRecipe("custard-pudding"); flush();
            config.applyThemeRecipe("moon-pearl"); flush();
            const durable = config.themeUndoRecord;
            config.applyThemeRecipe("grape-jelly");
            config.applyThemeRecipe("honey-toast");
            store.failSave();
            compare(config.material,"pearl");
            compare(config.themeUndoRecord.generation,durable.generation);
            verify(config.canUndoTheme);
            verify(config.undoThemeChange()); flush();
            compare(config.material,"pudding");
            compare(config.canUndoTheme,false);
        }
        function test_scoped_nonappearance_transfer_keeps_theme_history_and_role_undo() {
            config.applyOptions(config.normalized({surfaceMaterials:{panel:"inherit",dock:"paper",widget:"knit",control:"honey"}}));
            config.applyThemeRecipe("grape-jelly","material","dock"); flush();
            const generation = config.themeUndoRecord.generation;
            verify(config.importCustomization(JSON.stringify({format:"marshmallow-customization",version:1,
                settings:{appIconMode:"original",appIconTheme:"",appIconOverlay:false}}),"","icons")); flush();
            compare(config.themeUndoRecord.generation,generation);
            // Model an independent externally published update; don't invoke
            // setOption, which itself creates a new deliberate undo step.
            config.applyOptions(config.normalized(Object.assign({},config.editingOptions,
                {surfaceMaterials:{panel:"inherit",dock:"jelly",widget:"pearl",control:"honey"},memo:"보존"})));
            verify(config.undoThemeChange()); flush();
            compare(config.surfaceMaterials.dock,"paper");
            compare(config.surfaceMaterials.widget,"pearl");
            compare(config.appIconMode,"original");
            compare(config.memo,"보존");
        }
        function test_theme_undo_can_retry_after_a_failed_write() {
            config.applyThemeRecipe("custard-pudding"); flush();
            config.applyThemeRecipe("moon-pearl"); flush();
            compare(config.material, "pearl");
            verify(config.canUndoTheme);
            activate("undoTheme");
            compare(config.editingOptions.material, "pudding");
            compare(config.canUndoTheme, false, "the pending undo cannot be double submitted");
            store.failSave();
            compare(config.material, "pearl");
            compare(config.canUndoTheme, true, "a failed write retains the restore target");
            activate("undoTheme"); flush();
            compare(config.material, "pudding");
            compare(config.canUndoTheme, false);
        }
        function test_undo_behind_a_pending_recipe_restores_the_latest_previous_look() {
            config.applyThemeRecipe("custard-pudding");
            config.applyThemeRecipe("moon-pearl");
            verify(config.undoThemeChange());
            compare(config.editingOptions.material, "pudding");
            flush();
            compare(config.material, "pudding");
            compare(config.activeThemeRecipe, "custard-pudding");
            compare(config.canUndoTheme, false);
        }
        function test_failed_replacement_preserves_the_existing_theme_undo_data() {
            return [{tag: "reset"}, {tag: "import"}, {tag: "profile"}];
        }
        function test_failed_replacement_preserves_the_existing_theme_undo(data) {
            config.saveProfile("처음 모습"); flush();
            config.applyThemeRecipe("custard-pudding"); flush();
            config.applyThemeRecipe("moon-pearl"); flush();
            if (data.tag === "reset") verify(config.resetCustomization());
            else if (data.tag === "profile") verify(config.applyProfile("처음 모습"));
            else verify(config.importCustomization(JSON.stringify({format: "marshmallow-customization", version: 1,
                settings: Catalog.recipe("mint-ice")})));
            compare(config.canUndoTheme, false, "a pending replacement cannot race with another restore");
            store.failSave();
            compare(config.material, "pearl");
            verify(config.canUndoTheme, "failed replacement keeps the prior saved undo target");
            verify(config.undoThemeChange()); flush();
            compare(config.material, "pudding");
        }
        function test_saved_replacement_consumes_only_its_own_undo_generation() {
            config.applyThemeRecipe("custard-pudding"); flush();
            config.applyThemeRecipe("moon-pearl"); flush();
            config.resetCustomization(); flush();
            compare(config.canUndoTheme, false);
            config.applyThemeRecipe("honey-toast"); flush();
            config.resetCustomization();
            config.applyThemeRecipe("mint-ice");
            store.finishSave();
            verify(config.canUndoTheme, "the old reset cannot clear the later recipe's restore target");
            flush();
            compare(config.material, "sorbet");
            verify(config.undoThemeChange()); flush();
            compare(config.material, "milk");
        }
        function test_extended_profile_roundtrip_is_deep_and_excludes_favorites() {
            config.applyOptions(config.normalized({surfaceMaterials: {panel: "pearl", dock: "glass", widget: "knit", control: "jelly"},
                effectLayers: ["aurora", "foil"], effectStrength: 75, pressResponse: "squish", favoriteThemes: ["moon-pearl"],
                tasks: [{id: "private", text: "개인 할 일", done: false}], calendarWeekStart: "monday", mediaSeekStep: 30}));
            verify(config.saveProfile("달빛 놀이")); flush();
            const exported = config.exportCustomization();
            verify(!Object.prototype.hasOwnProperty.call(JSON.parse(exported).settings, "tasks"));
            config.setSurfaceMaterial("dock", "honey");
            config.setOption("effectLayers", ["sugar"]); flush();
            compare(config.customProfiles[0].settings.surfaceMaterials.dock, "glass");
            compare(config.customProfiles[0].settings.effectLayers.join(","), "aurora,foil");
            verify(config.importCustomization(exported)); flush();
            compare(config.surfaceMaterials.dock, "glass");
            compare(config.effectLayers.join(","), "aurora,foil");
            compare(config.effectStrength, 75);
            compare(config.pressResponse, "squish");
            compare(config.favoriteThemes.join(","), "moon-pearl");
            compare(config.tasks[0].text, "개인 할 일");
            compare(config.calendarWeekStart, "monday");
            compare(config.mediaSeekStep, 30);
        }
        function test_press_responses_respect_every_motion_off_switch() {
            const button = specimen(buttonComponent, {theme: config});
            verify(button !== null);
            const surface = button.background;
            for (const response of ["classic", "squish", "lift", "tilt"]) {
                config.applyOptions(config.normalized({pressResponse: response, animationsEnabled: true,
                    reducedMotion: false, motionStrength: 1, motionDistance: 16}));
                mousePress(button, 100, 24);
                tryVerify(() => surface.effectivePressure > 0.99, 1000);
                if (response === "squish") verify(surface.responseScaleX > 1 && surface.responseScaleY < 1);
                if (response === "lift") verify(surface.responseLift < 0);
                if (response === "tilt") verify(Math.abs(surface.responseRotation) > 0);
                mouseRelease(button, 100, 24);
                for (const off of [{reducedMotion: true}, {animationsEnabled: false}, {motionStrength: 0}, {motionDistance: 0}]) {
                    config.applyOptions(config.normalized(Object.assign({pressResponse: response, animationsEnabled: true,
                        reducedMotion: false, motionStrength: 1, motionDistance: 16}, off)));
                    mousePress(button, 100, 24);
                    compare(surface.responseScaleX, 1);
                    compare(surface.responseScaleY, 1);
                    compare(surface.responseRotation, 0);
                    compare(surface.responseLift, 0);
                    compare(surface.contentOffsetX, 0);
                    compare(surface.contentOffset, 0);
                    mouseRelease(button, 100, 24);
                }
            }
        }
    }
}
