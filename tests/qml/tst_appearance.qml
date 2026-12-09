// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/AppearanceColors.js" as Colors
import "../../companion-shell/ThemeCatalog.js" as Catalog

Item {
    id: root
    width: 820
    height: 1200
    Shell.Config { id: config }
    readonly property var nightPalettes: [
        {paper: "#211B20", card: "#382B31", tint: "#613644", berry: "#F4A9BD", ink: "#F9EDE3", secondary: "#D0B9BB"},
        {paper: "#231E19", card: "#3B3127", tint: "#57432E", berry: "#EFC597", ink: "#F9EEDB", secondary: "#D0BEA8"},
        {paper: "#201D27", card: "#38313F", tint: "#514161", berry: "#D2B9F3", ink: "#F3ECF3", secondary: "#C9BFD0"},
        {paper: "#1A2320", card: "#2E3B35", tint: "#354F44", berry: "#A1D9BD", ink: "#EEF2E7", secondary: "#B9CBBE"}
    ]
    Shell.AccentPreview {
        id: nightPreview
        visible: false
        width: 180
        theme: config
        samplePalette: root.nightPalettes[0]
        title: "어두운 화면"
        custom: true
        seed: "#000000"
    }
    Shell.AccentPreview {
        id: studioPreview
        visible: false
        width: 180
        theme: config
        samplePalette: config.lightPalettes.Strawberry
    }

    Component {
        id: recipePreview
        Shell.ThemePreview { theme: config; width: 264; height: 172 }
    }
    Component {
        id: appearanceComponent
        Shell.AppearanceSettings { width: 720; theme: config }
    }

    TestCase {
        readonly property var store: findChild(config, "settingsStore")
        name: "AdvancedAppearance"
        when: windowShown
        function init() {
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.settingsWritable = true;
            config.applyOptions(config.normalized({accentMode: "custom", animationsEnabled: false}));
            config.settingsMessage = "";
            store.writeCount = 0;
            store.persistedText = "";
            wait(20);
        }
        function test_visual_accessibility_switches_persist_independently() {
            failOnWarning(/.*/);
            config.applyOptions(config.normalized({material: "glass", opacityPercent: 82}));
            const settings = createTemporaryObject(appearanceComponent, root);
            settings.selectedSection = "behavior";
            const contrast = findChild(settings, "highContrastToggle");
            const solid = findChild(settings, "reduceTransparencyToggle");
            contrast.clicked();
            store.finishSave();
            compare(config.highContrast, true);
            compare(config.stroke, config.berry);
            verify(config.surfaceColor(true, "panel").a < 1);
            solid.clicked();
            store.finishSave();
            compare(config.usesBackdropBlur, false);
            for (const role of Catalog.surfaceRoles) compare(config.surfaceColor(true, role).a, 1);
            compare(JSON.parse(store.persistedText).reduceTransparency, true);
            contrast.clicked();
            store.finishSave();
            compare(config.highContrast, false);
            compare(config.surfaceColor(true).a, 1);
        }
        function test_tab_entry_scales_and_slides_only_with_spatial_motion() {
            failOnWarning(/.*/);
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: false}));
            const settings = createTemporaryObject(appearanceComponent, root);
            verify(settings !== null);
            const behavior = findChild(settings, "behaviorSection");
            settings.selectedSection = "behavior";
            verify(behavior.visible);
            fuzzyCompare(behavior.scale, 0.96, 0.001);
            verify(behavior.mapToItem(behavior.parent, 0, 0).y > behavior.y);
            tryVerify(() => Math.abs(behavior.scale - 1) < 0.001
                && Math.abs(behavior.mapToItem(behavior.parent, 0, 0).y - behavior.y) < 0.001);

            settings.selectedSection = "appearance";
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: true}));
            settings.selectedSection = "behavior";
            compare(behavior.scale, 1);
            fuzzyCompare(behavior.mapToItem(behavior.parent, 0, 0).y, behavior.y, 0.001);

            settings.selectedSection = "appearance";
            config.applyOptions(config.normalized({animationsEnabled: false, reducedMotion: false}));
            settings.selectedSection = "behavior";
            compare(behavior.scale, 1);
            fuzzyCompare(behavior.mapToItem(behavior.parent, 0, 0).y, behavior.y, 0.001);
        }
        function test_tab_exit_stays_visible_but_cannot_receive_input() {
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: false}));
            const settings = createTemporaryObject(appearanceComponent, root);
            const outgoing = findChild(settings, "themeStudioSection");
            settings.selectedSection = "behavior";
            verify(outgoing.visible);
            verify(!outgoing.enabled);
            tryCompare(outgoing, "visible", false, 3000);
        }
        function test_contrast_known_anchors_and_both_brightness_families() {
            compare(Colors.contrast("#000000", "#ffffff"), 21);
            compare(Colors.contrast("#123456", "#123456"), 1);
            verify(Math.abs(Colors.contrast("#ff0000", "#ffffff") - 3.9984767707539985) < 0.00001);
            // The live accent algorithm (Config.palette, every preview): ThemeCatalog.
            const families = config.flavours.map(name => [config.lightPalettes[name], false])
                .concat(root.nightPalettes.map(palette => [Object.assign({wallpaper: palette.card}, palette), true]));
            for (const [palette, dark] of families) {
                for (const seed of ["#000000", "#FFFFFF", "#FFFF00", "#00FFFF", "#FF0000", "#0000FF", "#00FF00", "#777777", "#934358"]) {
                    for (const mode of ["accent", "custom"]) {
                        const options = {colorMode: mode, customAccent: seed, customTint: "#DDB0EA", material: "milk", opacityPercent: 90,
                            surfaceMaterials: {panel: "glass", dock: "inherit", widget: "inherit", control: "inherit"}};
                        const result = Catalog.resolvePalette(palette, options, dark);
                        verify(/^#[0-9A-Fa-f]{6}$/.test(result.berry), seed);
                        for (const ground of Catalog.textBackgrounds(result, options))
                            verify(Colors.contrast(result.berry, ground) >= 4.5, mode + " " + seed + " readable on " + ground);
                    }
                }
            }
            verify(nightPreview.colors.adjusted);
            verify(nightPreview.contrastRatio >= 4.5);
        }
        function test_accent_preview_large_type_and_conservative_contrast_label() {
            const oldWidth = studioPreview.width;
            const oldOptions = studioPreview.themeOptions;
            const oldVisible = studioPreview.visible;
            try {
                studioPreview.visible = true;
                studioPreview.width = 180;
                studioPreview.themeOptions = config.normalized({textScale:1.0,colorMode:"accent",customAccent:"#934358"});
                const sample = findChild(studioPreview,"accentPreviewSpecimen");
                const selected = findChild(studioPreview,"accentPreviewSelectionInk");
                const action = findChild(studioPreview,"accentPreviewActionInk");
                const audit = findChild(studioPreview,"accentPreviewAudit");
                const oldSize = sample.font.pixelSize;
                const oldHeight = studioPreview.implicitHeight;
                const oldRatio = studioPreview.contrastRatio;
                studioPreview.themeOptions = config.normalized({textScale:1.3,colorMode:"accent",customAccent:"#934358"});
                tryVerify(() => sample.font.pixelSize > oldSize);
                tryVerify(() => studioPreview.implicitHeight > oldHeight);
                compare(studioPreview.contrastRatio,oldRatio);
                compare(studioPreview.contrastText(4.49),"4.4:1");
                compare(studioPreview.contrastText(4.5),"4.5:1");
                compare(studioPreview.contrastText(6.99),"6.9:1");
                compare(studioPreview.contrastText(NaN),"확인 불가");
                studioPreview.width = 100;
                tryVerify(() => sample.contentWidth <= sample.width + 1);
                for (const item of [sample, selected, action, audit]) {
                    verify(item.contentWidth <= item.width + 1);
                    verify(!item.truncated);
                    verify(item.mapToItem(studioPreview, 0, item.height).y <= studioPreview.implicitHeight + 1);
                }
                verify(audit.text.startsWith("강조색 최소 대비 "));
                verify(studioPreview.Accessible.name.includes(audit.text));
                compare(store.writeCount,0);
            } finally {
                studioPreview.width = oldWidth;
                studioPreview.themeOptions = oldOptions;
                studioPreview.visible = oldVisible;
            }
        }
        function test_complete_studio_draft_matches_live_palette_without_overwriting_its_accent() {
            for (const dark of [false, true]) {
                for (const mode of ["palette", "accent", "custom"]) {
                    const options = config.normalized({colorMode: mode, appearanceMode: dark ? "dark" : "light",
                        customAccent: "#00FFFF", customTint: "#DDB0EA", material: "honey", opacityPercent: 82,
                        surfaceMaterials: {panel: "glass", dock: "pearl", widget: "sorbet", control: "jelly"}});
                    config.applyOptions(options);
                    studioPreview.samplePalette = dark ? config.darkPalettes.Strawberry : config.lightPalettes.Strawberry;
                    studioPreview.dark = dark;
                    studioPreview.themeOptions = options;
                    compare(studioPreview.previewColorMode, mode);
                    compare(studioPreview.requestedSeed, "#00FFFF", "the old seed default cannot replace a complete studio draft");
                    compare(String(studioPreview.colors.accent).toLowerCase(), String(config.berry).toLowerCase());
                    compare(String(studioPreview.resolvedInk).toLowerCase(), String(config.ink).toLowerCase());
                    compare(String(studioPreview.resolvedSecondary).toLowerCase(), String(config.secondary).toLowerCase());
                    compare(studioPreview.resolvedPalette.paper, config.palette.paper);
                    compare(studioPreview.resolvedPalette.card, config.palette.card);
                    if (mode !== "palette") verify(studioPreview.contrastRatio >= 4.5);
                }
            }
            compare(store.writeCount, 0, "reading draft palettes never persists a preview");
        }
        function test_high_contrast_glass_and_press_colors_match_live_and_partial_recipe() {
            const options = config.normalized({colorMode: "palette", appearanceMode: "light",
                material: "glass", highContrast: true, reduceTransparency: true,
                pressColorMode: "custom", customPressColor: "#226688", animationsEnabled: true});
            config.applyOptions(options);
            studioPreview.samplePalette = config.lightPalettes.Strawberry;
            studioPreview.dark = false;
            studioPreview.themeOptions = options;
            compare(studioPreview.glassInk, false);
            compare(studioPreview.resolvedAccent, config.berry);
            compare(studioPreview.resolvedSecondary, config.secondary);
            compare(findChild(studioPreview, "accentPreviewSelection").color, config.tint);
            compare(findChild(studioPreview, "accentPreviewSelectionInk").color, config.berry);
            const samplePreview = createTemporaryObject(recipePreview, root, {values: {flavour: "Strawberry",
                material: "glass", colorMode: "palette", appearanceMode: "light",
                pressColorMode: "custom", customPressColor: "#226688"}});
            verify(samplePreview !== null);
            const sample = samplePreview.sampleTheme;
            compare(sample.highContrast, true);
            compare(sample.reduceTransparency, true);
            compare(sample.glassInk, false);
            compare(sample.berry, config.berry);
            compare(sample.stroke, config.stroke);
            compare(sample.pressed, config.pressed);
            compare(sample.pressedStrong, config.pressedStrong);
            compare(sample.pressRippleColor, config.pressRippleColor);
            studioPreview.themeOptions = null;
        }
        function test_legacy_complete_draft_uses_the_same_accent_only_glass_resolver() {
            const draft = {accentMode: "custom", customColorsEnabled: false, customAccent: "#FFFF00",
                material: "honey", opacityPercent: 82,
                surfaceMaterials: {panel: "glass", dock: "pearl", widget: "sorbet", control: "jelly"}};
            studioPreview.samplePalette = config.lightPalettes.Strawberry;
            studioPreview.dark = false;
            studioPreview.themeOptions = draft;
            const expected = Catalog.resolvePalette(studioPreview.samplePalette, draft, false);
            compare(studioPreview.previewColorMode, "accent");
            compare(studioPreview.resolvedPalette.paper, studioPreview.samplePalette.paper);
            compare(String(studioPreview.colors.accent).toLowerCase(), expected.berry.toLowerCase());
            verify(studioPreview.contrastRatio >= 4.5);
            studioPreview.themeOptions = null;
        }
    }
}
