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
    Shell.AccentSettings { id: settings; width: 760; theme: config }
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

    TestCase {
        readonly property var store: findChild(config, "settingsStore")
        name: "AdvancedAppearance"
        when: windowShown
        function init() {
            settings.forceActiveFocus();
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.settingsWritable = true;
            config.applyOptions(config.normalized({accentMode: "custom", animationsEnabled: false}));
            config.settingsMessage = "";
            store.writeCount = 0;
            store.persistedText = "";
            settings.width = 760;
            settings.validationAttempted = false;
            findChild(settings, "customAccentInput").text = config.customAccent;
            wait(20);
        }
        function test_hex_entry_is_validated_without_truncating_into_a_different_color() {
            const input = findChild(settings, "customAccentInput");
            for (const invalid of ["red", "#abc", "#12345678", "#gggggg", "#12345x"]) {
                input.forceActiveFocus(Qt.TabFocusReason);
                input.text = invalid;
                keyClick(Qt.Key_Return);
                compare(store.writeCount, 0);
                compare(config.customAccent, "#934358");
                verify(settings.validationAttempted);
                compare(settings.draftColor, "");
            }
            input.text = "  #ABCDEF  ";
            keyClick(Qt.Key_Return);
            compare(store.writeCount, 1);
            compare(config.customAccent, "#934358", "a requested colour is not yet a saved colour");
            store.finishSave();
            compare(config.customAccent, "#ABCDEF");
        }
        function test_live_preview_does_not_save_until_apply_is_pressed() {
            const input = findChild(settings, "customAccentInput");
            input.forceActiveFocus(Qt.TabFocusReason);
            input.text = "#FFFFFF";
            const preview = findChild(settings, "accentLightPreview");
            verify(preview.colors.adjusted);
            verify(preview.contrastRatio >= 4.5);
            compare(store.writeCount, 0);
            compare(config.customAccent, "#934358");
            mouseClick(findChild(settings, "applyCustomAccent"));
            compare(store.writeCount, 1);
            store.finishSave();
            compare(config.customAccent, "#FFFFFF");
            verify(Colors.contrast(String(config.berry), String(config.paper)) >= 4.5);
            verify(Colors.contrast(String(config.berry), String(config.card)) >= 4.5);
            verify(Colors.contrast(String(config.berry), String(config.tint)) >= 4.5);
        }
        function test_failed_color_save_keeps_the_saved_shell_colors() {
            const input = findChild(settings, "customAccentInput");
            const before = String(config.berry);
            input.text = "#0000FF";
            mouseClick(findChild(settings, "applyCustomAccent"));
            compare(config.editingOptions.customAccent, "#0000FF");
            store.failSave();
            compare(config.customAccent, "#934358");
            compare(String(config.berry), before);
            verify(config.settingsMessage.indexOf("저장하지 못했습니다") >= 0);
        }
        function test_return_to_palette_mode_and_swatches_use_real_controls() {
            mouseClick(findChild(settings, "accentSwatch_바다"));
            store.finishSave();
            compare(config.customAccent, "#3978BA");
            const picker = findChild(settings, "accentMode");
            mouseClick(picker, picker.width / 4, picker.height / 2);
            compare(config.editingOptions.accentMode, "palette");
            store.finishSave();
            compare(String(config.berry).toLowerCase(), config.palette.berry.toLowerCase());
            compare(findChild(settings, "customAccentInput").enabled, false);
        }
        function test_radius_keyboard_changes_preview_and_can_be_reversed_before_save() {
            const slider = findChild(settings, "surfaceRadiusSlider");
            const preview = findChild(settings, "accentLightPreview");
            slider.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(config.editingOptions.surfaceRadius, 18);
            compare(preview.cornerRadius, 18);
            compare(config.radius, 16);
            keyClick(Qt.Key_Left);
            compare(config.editingOptions.surfaceRadius, 16);
            store.finishSave();
            tryCompare(store, "writeCount", 2);
            store.finishSave();
            compare(config.radius, 16);
        }
        function test_narrow_layout_keeps_inputs_and_swatches_inside_the_section() {
            settings.width = 300;
            wait(30);
            for (const name of ["customAccentInput", "applyCustomAccent", "accentSwatch_장미", "accentSwatch_바다", "accentSwatch_흑연"]) {
                const item = findChild(settings, name);
                const pos = item.mapToItem(settings, 0, 0);
                verify(item.height >= 48 && item.width >= 48, name + " is a touch target");
                verify(pos.x >= 0 && pos.x + item.width <= settings.width + 1, name + " fits at 300px");
            }
        }
        function test_contrast_known_anchors_and_both_brightness_families() {
            compare(Colors.contrast("#000000", "#ffffff"), 21);
            compare(Colors.contrast("#123456", "#123456"), 1);
            verify(Math.abs(Colors.contrast("#ff0000", "#ffffff") - 3.9984767707539985) < 0.00001);
            const palettes = config.flavours.map(name => config.lightPalettes[name]).concat(root.nightPalettes);
            for (const palette of palettes) {
                for (const seed of ["#000000", "#ffffff", "#ffff00", "#00ffff", "#ff0000", "#0000ff", "#00ff00", "#777777", "#934358"]) {
                    const result = Colors.paletteAccent(seed, palette);
                    verify(/^#[0-9a-f]{6}$/.test(result.accent));
                    verify(result.contrast >= 4.5, seed + " remains readable against all opaque surfaces");
                    verify(Colors.contrast(result.accent, palette.paper) >= 4.5, "strong-button text stays readable");
                    verify(Colors.contrast(result.accent, palette.card) >= 4.5);
                    verify(Colors.contrast(result.accent, result.tint) >= 4.5);
                }
            }
            verify(nightPreview.colors.adjusted);
            verify(nightPreview.contrastRatio >= 4.5);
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
