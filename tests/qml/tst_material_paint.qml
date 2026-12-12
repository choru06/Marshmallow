// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

// C9: textured finishes and shadows are cached rasters. Colour fades, sheet
// resizes and press depth must not repaint them on every frame.
Item {
    id: root
    width: 600
    height: 400
    Shell.Config { id: config }
    Component {
        id: buttonComponent
        Shell.PressSurface { x: 40; y: 40; width: 200; height: 64; theme: config; raised: true }
    }
    Component {
        id: plainComponent
        Shell.MaterialSurface {
            width: 200; height: 96; theme: config
            materialOverride: "milk"; decorationOverride: "none"; effectLayersOverride: []
        }
    }
    Component {
        id: shadowComponent
        Item {
            width: 200; height: 96
            property alias shadow: probe
            Shell.SurfaceShadow {
                id: probe
                theme: config
                cornerRadius: 16
            }
        }
    }
    Component {
        id: nativeHostComponent
        Window {
            id: host
            width: 420; height: 240
            visible: false
            property alias face: face
            Shell.PressSurface {
                id: face
                x: 40; y: 40; width: 200; height: 64
                theme: config
                raised: true
            }
        }
    }
    SignalSpy { id: finishPaints; signalName: "paint" }
    SignalSpy { id: shadowPaints; signalName: "paint" }
    NumberAnimation { id: grow; property: "width"; from: 200; to: 420; duration: 400 }
    TestCase {
        name: "MaterialPaint"
        when: windowShown
        function init() {
            config.onBatteryPower = false;
            config.applyOptions(config.normalized({material: "pudding", animationsEnabled: true, reducedMotion: false,
                                                  motionStrength: 1, motionDistance: 12}));
        }
        function make() {
            const surface = createTemporaryObject(buttonComponent, root);
            verify(surface !== null);
            tryVerify(() => surface.finishRaster !== null);
            const finish = surface.finishRaster;
            verify(finish.visible, "the textured finish is drawn");
            finishPaints.target = finish;
            tryVerify(() => finish.available);
            wait(200);
            finishPaints.clear();
            return surface;
        }
        function test_only_opted_in_surfaces_create_the_glass_edges() {
            const face = createTemporaryObject(plainComponent, root);
            verify(!!face);
            compare(findChild(face, "surfaceHairline"), null);
            compare(findChild(face, "surfaceSpecularRim"), null);
            face.glassEdge = true;
            const edge = findChild(face, "surfaceHairline");
            const rim = findChild(face, "surfaceSpecularRim");
            verify(!!edge && edge.visible && !!rim && rim.visible);
            compare(edge.radius, face.radius);
            face.radius = 10;
            compare(edge.radius, 10);
            config.highContrast = true;
            compare(edge.border.width, 2);
            verify(!rim.visible);
            face.glassEdge = false;
            tryVerify(() => !findChild(face, "surfaceHairline"));
        }
        function test_role_optical_channels_are_live_and_do_not_change_other_roles() {
            const panel = createTemporaryObject(plainComponent, root, {surfaceRole:"panel",materialOverride:"pudding",x:40,y:30});
            const dock = createTemporaryObject(plainComponent, root, {surfaceRole:"dock",materialOverride:"pudding",x:40,y:160});
            verify(panel !== null && dock !== null);
            tryVerify(() => panel.finishRaster !== null && dock.finishRaster !== null);
            const before = panel.finishRaster, dockBefore = dock.finishRaster;
            const optics = config.normalized({surfaceOptics:{panel:{glossStrength:0,textureStrength:81}}}).surfaceOptics;
            config.surfaceOptics = optics;
            tryCompare(before,"gloss",0);
            tryCompare(before,"texture",0.81);
            compare(dockBefore.gloss,config.glossStrength / 100);
            compare(dockBefore.texture,config.textureStrength / 100);
            compare(panel.finishRaster,before);
            panel.glossOverride = 25;
            tryCompare(before,"gloss",0.25);
            panel.glossOverride = -1;
            tryCompare(before,"gloss",0);
            config.surfaceOptics = config.normalized({}).surfaceOptics;
            tryCompare(before,"gloss",config.glossStrength / 100);
            tryCompare(before,"texture",config.textureStrength / 100);
            panel.preserveContentColor = true;
            compare(panel.finishRequested,false);
        }
        function test_unused_finish_defers_creation_and_reuses_first_raster() {
            const surface = createTemporaryObject(plainComponent, root);
            verify(surface !== null);
            compare(surface.finishRaster, null);
            surface.visible = false;
            surface.materialOverride = "pudding";
            surface.width = 240;
            compare(surface.finishRaster, null);
            surface.visible = true;
            tryVerify(() => surface.finishRaster !== null);
            const finish = surface.finishRaster;
            tryVerify(() => finish.available);
            tryCompare(finish, "width", 240);
            surface.preserveContentColor = true;
            compare(finish.visible, false);
            surface.width = 280;
            wait(100);
            compare(finish.width, 240);
            surface.preserveContentColor = false;
            compare(surface.finishRaster, finish);
            tryCompare(finish, "width", 280);
            surface.materialOverride = "milk";
            compare(finish.visible, false);
            surface.materialOverride = "pudding";
            compare(surface.finishRaster, finish);
            compare(finish.visible, true);
        }
        function test_first_finish_is_cancelled_before_creation_and_reuses_latest_state() {
            const surface = createTemporaryObject(plainComponent, root);
            verify(surface !== null);
            compare(surface.finishRaster, null);
            surface.effectLayersOverride = ["sugar"];
            verify(surface.finishRequested);
            compare(surface.finishRaster, null, "do not instantiate inside a binding notification");
            surface.effectLayersOverride = [];
            wait(50);
            compare(surface.finishRaster, null, "withdrawn finish must not allocate a raster");
            surface.effectLayersOverride = ["aurora"];
            surface.width = 0;
            wait(50);
            compare(surface.finishRaster, null, "zero-size surface must not allocate");
            surface.width = 240;
            surface.effectLayersOverride = ["prism", "sugar"];
            tryVerify(() => surface.finishRaster !== null);
            const finish = surface.finishRaster;
            compare(finish.effectLayers, ["prism", "sugar"]);
            tryCompare(finish, "width", 240);
            surface.visible = false;
            surface.effectLayersOverride = ["foil"];
            wait(50);
            compare(surface.finishRaster, finish);
            compare(finish.visible, false);
            surface.visible = true;
            tryCompare(finish, "visible", true);
            compare(surface.finishRaster, finish);
            compare(finish.effectLayers, ["foil"]);
        }
        function test_first_finish_respects_policy_data() {
            return [
                {tag: "high-contrast", options: {highContrast: true}},
                {tag: "simple", options: {graphicsQuality: "simple"}},
                {tag: "battery", options: {graphicsQuality: "detail", graphicsOnBattery: true}, battery: true},
                {tag: "semantic", preserve: true},
                {tag: "transparent", transparent: true},
                {tag: "hidden-parent", hiddenParent: true}
            ];
        }
        function test_first_finish_respects_policy(data) {
            config.applyOptions(data.options || {});
            config.onBatteryPower = data.battery === true;
            const host = createTemporaryObject(plainComponent, root, {visible: !data.hiddenParent});
            verify(host !== null);
            const surface = createTemporaryObject(plainComponent, host, {
                materialOverride: "pudding", preserveContentColor: data.preserve === true,
                color: data.transparent ? "#00000000" : config.card
            });
            verify(surface !== null);
            compare(surface.finishRaster, null);
            surface.width = 260;
            config.onBatteryPower = false;
            config.applyOptions({highContrast: false, graphicsQuality: "balanced"});
            surface.preserveContentColor = false;
            surface.color = config.card;
            host.visible = true;
            tryVerify(() => surface.finishRaster !== null);
            tryCompare(surface.finishRaster, "width", 260);
        }
        function test_zero_strength_recipe_retains_canvas_across_strength_edits() {
            const surface = createTemporaryObject(plainComponent, root, {
                materialOverride: "pudding", glossOverride: 0, textureOverride: 0
            });
            verify(surface !== null);
            wait(100);
            verify(surface.finishRequested);
            verify(!surface.firstFinishRequested);
            compare(surface.finishRaster,null,"never allocate an initially empty raster");
            surface.glossOverride = 60;
            tryVerify(() => surface.finishRaster !== null && surface.finishRaster.available);
            const finish = surface.finishRaster;
            wait(100);
            const painted = grabImage(surface);
            surface.glossOverride = 0;
            compare(surface.finishRaster, finish);
            compare(finish.visible, true);
            tryVerify(() => !grabImage(surface).equals(painted));
            const cleared = grabImage(surface);
            finishPaints.target = finish;
            wait(100);
            finishPaints.clear();
            surface.effectStrengthOverride = 90;
            surface.decorationStrengthOverride = 100;
            config.applyOptions({graphicsQuality:"detail"});
            wait(100);
            compare(finishPaints.count,0,"dormant channels do not request another paint");
            verify(grabImage(surface).equals(cleared));
            surface.textureOverride = 70;
            tryVerify(() => finishPaints.count > 0);
            compare(surface.finishRaster,finish);
        }
        function test_finish_policy_is_live_and_noop_recipes_do_not_paint() {
            const surface = make();
            const finish = findChild(surface, "materialFinish");
            surface.materialOverride = "milk";
            surface.glossOverride = 0;
            surface.textureOverride = 0;
            surface.decorationOverride = "none";
            surface.effectLayersOverride = [];
            compare(finish.visible, false);
            const oldWidth = finish.width;
            surface.width += 50;
            wait(100);
            compare(finish.width, oldWidth);
            surface.materialOverride = "marshmallow";
            surface.glossOverride = 60;
            tryCompare(finish, "visible", true);
            tryCompare(finish, "width", surface.width);
            config.applyOptions({highContrast:true});
            compare(finish.visible, false);
            compare(surface.gpuGlassSurface, false);
            config.applyOptions({highContrast:false});
            tryCompare(finish, "visible", true);
            surface.preserveContentColor = true;
            compare(finish.visible, false);
            compare(surface.gpuGlassSurface, false);
        }
        function test_marshmallow_pore_raster_holds_then_repaints_at_final_size() {
            config.applyOptions({graphicsQuality: "balanced", highContrast: false});
            const surface = createTemporaryObject(plainComponent, root, {
                width: 136, height: 144, materialOverride: "marshmallow",
                textureOverride: 100, glossOverride: 0
            });
            verify(surface !== null);
            tryVerify(() => surface.finishRaster !== null && surface.finishRaster.available);
            const finish = surface.finishRaster;
            tryCompare(finish, "width", 136);
            finishPaints.target = finish;
            wait(150);
            finishPaints.clear();
            surface.holdFinishRaster = true;
            surface.width = 200;
            surface.width = 424;
            wait(100);
            compare(finish.width, 136);
            compare(finishPaints.count, 0);
            surface.holdFinishRaster = false;
            tryCompare(finish, "width", 424);
            tryVerify(() => finishPaints.count > 0);
            wait(100);
            finishPaints.clear();
            config.applyOptions({graphicsQuality: "detail"});
            tryVerify(() => finishPaints.count > 0);
            compare(surface.finishRaster, finish);
            config.applyOptions({graphicsQuality: "simple"});
            tryCompare(finish, "visible", false);
            config.applyOptions({graphicsQuality: "balanced"});
            tryCompare(finish, "visible", true);
            compare(surface.finishRaster, finish);
            config.applyOptions({highContrast: true});
            tryCompare(finish, "visible", false);
            config.applyOptions({highContrast: false});
        }
        function test_colour_fade_does_not_repaint_the_finish() {
            const surface = make();
            surface.hovered = true;
            wait(400);
            surface.hovered = false;
            wait(400);
            surface.pressed = true;
            wait(300);
            surface.pressed = false;
            wait(400);
            verify(finishPaints.count <= 1, "repainted " + finishPaints.count + " times for colour changes");
        }
        function test_tactile_rim_respects_quality_and_semantic_states() {
            const surface = make();
            config.applyOptions({material: "milk"});
            const rim = findChild(surface, "pressTactileRim");
            verify(rim !== null);
            compare(rim.visible, false);
            surface.pressed = true;
            tryVerify(() => surface.rimPress > 0.9);
            compare(rim.visible, true);
            verify(rim.edgeFraction * rim.height <= 6.001);
            compare(findChild(surface, "materialFinish").visible, false,
                    "the default milk face has no animated raster finish");
            surface.strong = true;
            compare(rim.visible, false);
            surface.strong = false;
            surface.selected = true;
            compare(rim.visible, false);
            surface.selected = false;
            surface.keyboardFocus = true;
            compare(rim.visible, false);
            surface.keyboardFocus = false;
            surface.baseColor = "transparent";
            compare(rim.visible, false);
            surface.baseColor = config.card;
            compare(rim.visible, true);
            config.applyOptions({graphicsQuality: "simple"});
            compare(rim.visible, false);
            config.applyOptions({graphicsQuality: "balanced"});
            compare(rim.visible, true);
            config.applyOptions({glossStrength: 0, textureStrength: 0});
            compare(rim.visible, false);
            config.applyOptions({glossStrength: 60, textureStrength: 45});
            compare(rim.visible, true);
            config.applyOptions({reducedMotion: true});
            compare(rim.visible, false);
            compare(surface.rimPress, 0);
            compare(surface.rimLift, 0);
        }

        // Exercise the unthrottled path independently of host paint speed.
        function test_cheap_finish_is_never_stretched_while_resizing() {
            const surface = make();
            const finish = findChild(surface, "materialFinish");
            finish.throttleAboveMs = Infinity;
            grow.target = surface;
            grow.restart();
            let checked = 0;
            while (grow.running) {
                wait(16);
                if (!grow.running) break;
                // The raster is resized in the same turn as the surface.
                compare(finish.width, surface.width, "raster follows the surface");
                checked += 1;
            }
            verify(checked >= 5);
            wait(100);
            compare(finish.width, 420);
        }
        // A costly finish (a whole sheet) is throttled and stretched in between.
        function test_costly_resize_animation_repaints_a_few_times_and_ends_exact() {
            const surface = make();
            findChild(surface, "materialFinish").throttleAboveMs = -1;
            grow.target = surface;
            grow.restart();
            tryCompare(grow, "running", false, 2000);
            wait(200);
            verify(finishPaints.count >= 1, "the final size is painted");
            verify(finishPaints.count <= 8, "repainted " + finishPaints.count + " times in a 400 ms resize");
            const finish = findChild(surface, "materialFinish");
            compare(finish.width, 420);
        }
        function test_explicit_hold_freezes_finish_geometry_until_settled() {
            const surface = make();
            const finish = findChild(surface, "materialFinish");
            finish.throttleAboveMs = -1;
            // A size read from a property stays a live reference; keep numbers.
            const originalWidth = finish.rasterSize.width;
            const originalRadius = finish.rasterRadius;
            // Enter a hold while a previously throttled resize is pending.
            surface.width += 4;
            surface.width += 4;
            surface.holdFinishRaster = true;
            verify(finish.holdRaster);
            const heldWidth = finish.rasterSize.width, heldHeight = finish.rasterSize.height;
            wait(120);
            finishPaints.clear();
            for (let i = 0; i < 12; ++i) {
                surface.width += 12;
                surface.height += 2;
                finish.cornerRadius = 12 + i;
                wait(10);
                compare(finish.rasterSize.width, heldWidth);
                compare(finish.rasterSize.height, heldHeight);
                compare(finish.rasterRadius, originalRadius);
            }
            compare(finishPaints.count, 0, "geometry changes reuse the cached finish");
            surface.holdFinishRaster = false;
            tryCompare(finish, "width", surface.width);
            compare(finish.rasterRadius, 23);
            tryVerify(() => finishPaints.count > 0);
            wait(120);
            verify(finishPaints.count <= 2, "only the final geometry is refreshed");
            verify(originalWidth < finish.rasterSize.width, "the settled raster took the final geometry");
        }

        function test_graphics_quality_reduces_raster_work_and_restores_appearance() {
            const surface = make();
            const finish = findChild(surface, "materialFinish");
            const shadow = findChild(surface, "shadowRaster");
            verify(shadow !== null);
            compare(config.graphicsQuality, "balanced");
            const originalColor = surface.color;
            config.applyOptions({graphicsQuality: "simple"});
            compare(finish.visible, false);
            compare(shadow.visible, false);
            compare(surface.color, originalColor);
            compare(config.animationsEnabled, true);
            const oldFinish = finish.width, oldShadow = shadow.width;
            surface.width += 50;
            wait(50);
            compare(finish.width, oldFinish);
            compare(shadow.width, oldShadow);
            config.applyOptions({graphicsQuality: "detail"});
            tryCompare(finish, "visible", true);
            tryCompare(shadow, "visible", true);
            tryCompare(finish, "width", surface.width);
            compare(finish.throttleAboveMs, 8);
            compare(shadow.throttleAboveMs, 8);
            config.applyOptions({graphicsQuality: "balanced"});
            compare(finish.throttleAboveMs, 4);
        }

        function test_optional_battery_mode_uses_simple_rendering_then_restores_chosen_quality() {
            const surface = make();
            const finish = findChild(surface, "materialFinish");
            config.applyOptions({graphicsQuality: "detail", graphicsOnBattery: true});
            compare(finish.visible, true);
            config.onBatteryPower = true;
            compare(finish.visible, false);
            compare(config.graphicsQuality, "detail");
            config.onBatteryPower = false;
            tryCompare(finish, "visible", true);
            compare(finish.throttleAboveMs, 8);
        }

        function test_hidden_finish_does_not_resize_its_raster_until_shown() {
            const surface = make();
            const finish = findChild(surface, "materialFinish");
            const oldWidth = finish.width;
            surface.preserveContentColor = true;
            compare(finish.visible, false);
            for (let i = 0; i < 20; ++i) surface.width = 220 + i;
            wait(100);
            compare(finish.width, oldWidth);
            surface.preserveContentColor = false;
            tryCompare(finish, "width", surface.width);
            compare(finish.visible, true);
        }

        function test_shadow_first_use_does_not_allocate_restricted_backends_data() {
            return [{tag:"raster",graph:false},{tag:"scene-graph",graph:true}];
        }
        function test_shadow_first_use_does_not_allocate_restricted_backends(data) {
            const host = createTemporaryObject(shadowComponent, root, {visible:false});
            verify(host !== null);
            const shadow = host.shadow;
            shadow.sceneGraphEnabled = data.graph;
            const loader = findChild(shadow, "shadowRenderer");
            verify(loader !== null);
            compare(loader.item, null);
            shadow.strength = 0;
            host.visible = true;
            wait(50);
            compare(loader.item, null);
            shadow.strength = 1;
            host.visible = false;
            wait(50);
            compare(loader.item, null, "withdraw before first-use delivery");
            host.visible = true;
            tryVerify(() => loader.item !== null);
            const cached = loader.item;
            compare(cached.objectName, data.graph ? "shadowSceneGraph" : "shadowRaster");
            config.applyOptions({graphicsQuality:"simple"});
            tryCompare(cached, "visible", false);
            compare(loader.item, cached);
            config.applyOptions({graphicsQuality:"balanced"});
            tryCompare(cached, "visible", true);
            compare(loader.item, cached);
            host.visible = false;
            shadow.sceneGraphEnabled = !data.graph;
            wait(50);
            compare(loader.item, cached, "do not allocate the newly selected backend while hidden");
            host.visible = true;
            tryVerify(() => loader.item !== null && loader.item !== cached);
            compare(loader.item.objectName, data.graph ? "shadowRaster" : "shadowSceneGraph");
        }
        function test_native_hidden_window_defers_both_cached_surfaces() {
            const host = createTemporaryObject(nativeHostComponent, root);
            verify(host !== null);
            const surface = host.face;
            compare(surface.paintPresented, false);
            compare(surface.finishRaster, null);
            compare(findChild(surface, "shadowRaster"), null);
            host.show();
            tryVerify(() => surface.paintPresented && surface.finishRaster !== null);
            tryVerify(() => findChild(surface, "shadowRaster") !== null);
            const raster = findChild(surface, "shadowRaster");
            const finish = surface.finishRaster;
            tryCompare(finish, "width", 200);
            tryVerify(() => raster.width > 200);
            host.hide();
            tryCompare(surface, "paintPresented", false);
            const oldShadowWidth = raster.width;
            surface.width = 310;
            config.applyOptions({shadowStrength: 80, glossStrength: 30});
            wait(100);
            compare(finish.width, 200);
            compare(raster.width, oldShadowWidth);
            host.show();
            tryCompare(finish, "width", 310);
            tryVerify(() => raster.width > 310);
            compare(surface.finishRaster, finish);
            host.hide();
        }
        function test_zero_shadow_strength_retains_cache_but_stops_paint() {
            const surface = make();
            const raster = findChild(surface, "shadowRaster");
            shadowPaints.target = raster;
            config.applyOptions({shadowStrength: 0});
            tryCompare(raster, "visible", false);
            wait(60);
            shadowPaints.clear();
            const width = raster.width;
            surface.width += 70;
            wait(100);
            compare(raster.width, width);
            compare(shadowPaints.count, 0);
            config.applyOptions({shadowStrength: 80});
            tryCompare(raster, "visible", true);
            tryVerify(() => raster.width > width);
            tryVerify(() => shadowPaints.count > 0);
        }
        function test_hidden_shadow_defers_changes_and_repaints_on_reveal() {
            const surface = make();
            const raster = findChild(surface, "shadowRaster");
            verify(raster !== null);
            const turn = findChild(raster, "shadowPaintTurn");
            verify(turn !== null);
            shadowPaints.target = raster;
            config.applyOptions({graphicsQuality: "simple"});
            tryCompare(raster, "visible", false);
            wait(60);
            shadowPaints.clear();
            const oldWidth = raster.width;
            for (let i = 0; i < 20; ++i) {
                surface.width += 1;
                config.applyOptions({shadowStrength: 20 + i});
            }
            verify(!turn.running);
            verify(raster.paintDirty);
            wait(100);
            compare(shadowPaints.count, 0, "hidden shadow must not paint");
            compare(raster.width, oldWidth);
            config.applyOptions({graphicsQuality: "balanced"});
            tryCompare(raster, "visible", true);
            tryVerify(() => raster.width > oldWidth);
            tryVerify(() => shadowPaints.count > 0);
            tryCompare(raster, "paintDirty", false);
            wait(120);
            verify(shadowPaints.count <= 2, "reveal paints the current geometry and tone, not the hidden edits");
        }

        function test_shadow_tone_follows_palette_and_high_contrast_without_geometry_changes() {
            const surface = make();
            const raster = findChild(surface, "shadowRaster");
            let shadow = null;
            for (const child of surface.children)
                for (const inner of (child.item ? [child.item] : []))
                    if (inner.depth !== undefined) shadow = inner;
            verify(shadow && shadow.tone !== undefined);
            const originalTone = shadow.tone.toString();
            const originalPadding = shadow.padding;
            const originalSize = Qt.size(shadow.width, shadow.height);
            shadowPaints.target = raster;
            shadowPaints.clear();
            config.applyOptions({flavour:"Mint"});
            tryVerify(() => shadow.tone.toString() !== originalTone);
            tryVerify(() => shadowPaints.count > 0);
            compare(shadow.padding, originalPadding);
            compare(Qt.size(shadow.width,shadow.height),originalSize);
            config.applyOptions({highContrast:true});
            fuzzyCompare(shadow.tone.r,shadow.tone.g,0.005);
            fuzzyCompare(shadow.tone.g,shadow.tone.b,0.005);
            compare(shadow.padding,originalPadding);
        }
        function test_shadow_cache_tracks_padding_after_throttled_resize() {
            const surface = make();
            let shadow = null;
            for (const child of surface.children)
                for (const inner of (child.item ? [child.item] : []))
                    if (inner.depth !== undefined) shadow = inner;
            verify(shadow !== null);
            const raster = findChild(shadow, "shadowRaster");
            raster.throttleAboveMs = -1;
            shadow.depth = 1.5;
            surface.width = 360;
            tryCompare(raster, "rasterPadding", shadow.padding);
            tryCompare(raster, "width", shadow.width);
            compare(raster.rasterRadius, shadow.cornerRadius);
        }
        function test_finish_radius_is_cached_with_the_raster_geometry() {
            const surface = make();
            const finish = findChild(surface, "materialFinish");
            finish.throttleAboveMs = -1;
            finish.cornerRadius = 20;
            finish.targetWidth = 360;
            finish.cornerRadius = 8;
            tryCompare(finish, "width", 360);
            tryCompare(finish, "rasterRadius", 8);
            finish.cornerRadius = -1;
            tryCompare(finish, "rasterRadius", 0);
        }
        function test_press_depth_repaints_the_shadow_in_steps() {
            const surface = make();
            let shadow = null;
            for (const child of surface.children)
                for (const inner of (child.item ? [child.item] : []))
                    if (inner.depth !== undefined) shadow = inner;
            verify(shadow !== null, "raised surfaces cast a shadow");
            shadowPaints.target = findChild(shadow, "shadowRaster");
            shadowPaints.clear();
            surface.pressed = true;
            wait(400);
            surface.pressed = false;
            wait(600);
            verify(shadowPaints.count <= 12, "shadow repainted " + shadowPaints.count + " times for one press");
        }
    }
}
