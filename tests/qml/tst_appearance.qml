// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/AppearanceColors.js" as Colors

Item {
    id: root
    width: 820
    height: 1200
    property bool showStudio: false
    Shell.Config { id: config }
    Shell.AccentSettings { id: settings; width: 760; theme: config; visible: !root.showStudio }
    Shell.FocusScrollView {
        id: studioViewport
        visible: root.showStudio
        width: 780
        height: 1100
        Shell.ThemeStudio { id: studio; theme: config; width: studioViewport.availableWidth; mode: "mix" }
    }
    Component {
        id: appearanceComponent
        Shell.AppearanceSettings { theme: config; width: 760 }
    }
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

    TestCase {
        readonly property var store: findChild(config, "settingsStore")
        readonly property string defaultAccent: config.normalized({}).customAccent
        name: "AdvancedAppearance"
        when: windowShown
        function init() {
            failOnWarning(/.*/);
            root.showStudio = false;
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
            studio.colorComparisonOpen = false;
            studio.syncColorFields(true);
            studioViewport.width = 780;
            studioViewport.height = 1100;
            studioViewport.scrollToTop();
            wait(20);
        }
        function flush() {
            for (let i = 0; i < 4 && (config.pendingOptions || config.queuedOptions); i++) {
                if (config.pendingOptions) store.finishSave();
                wait(0);
            }
        }
        function focusStudioControl(name) {
            const item = findChild(studio, name);
            verify(item !== null, name + " exists");
            item.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            return item;
        }
        function test_hex_entry_is_validated_without_truncating_into_a_different_color() {
            const input = findChild(settings, "customAccentInput");
            for (const invalid of ["red", "#abc", "#12345678", "#gggggg", "#12345x"]) {
                input.forceActiveFocus(Qt.TabFocusReason);
                input.text = invalid;
                keyClick(Qt.Key_Return);
                compare(store.writeCount, 0);
                compare(config.customAccent, defaultAccent);
                verify(settings.validationAttempted);
                compare(settings.draftColor, "");
            }
            input.text = "  #ABCDEF  ";
            keyClick(Qt.Key_Return);
            compare(store.writeCount, 1);
            compare(config.customAccent, defaultAccent, "a requested colour is not yet a saved colour");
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
            compare(config.customAccent, defaultAccent);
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
            compare(config.customAccent, defaultAccent);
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
            const before = config.radius;
            slider.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(config.editingOptions.surfaceRadius, before + 2);
            compare(config.editingOptions.surfaceRoundness, before + 2);
            compare(preview.cornerRadius, before + 2);
            compare(config.radius, before);
            keyClick(Qt.Key_Left);
            compare(config.editingOptions.surfaceRadius, before);
            store.finishSave();
            tryCompare(store, "writeCount", 2);
            store.finishSave();
            compare(config.radius, before);
        }
        function test_main_appearance_has_one_color_editor() {
            const appearance = createTemporaryObject(appearanceComponent, root);
            verify(appearance !== null);
            verify(findChild(appearance, "themeStudio") !== null);
            compare(findChild(appearance, "accentSettings"), null, "the standalone editor is not duplicated below the studio");
        }
        function test_studio_modes_share_fields_and_preserve_background_for_accent_only() {
            root.showStudio = true;
            config.applyOptions(config.normalized({appearanceMode: "light", flavour: "Mint", animationsEnabled: false}));
            const picker = focusStudioControl("themeColorMode");
            mouseClick(picker, picker.width / 2, picker.height / 2);
            compare(config.editingOptions.accentMode, "custom");
            compare(config.editingOptions.customColorsEnabled, false);
            const tint = findChild(studio, "customTintField");
            compare(tint.enabled, false);
            const previousTint = config.customTint;
            focusStudioControl("customAccentField").text = "#2b7ba5";
            tint.text = "#invalid";
            const apply = focusStudioControl("applyCustomColors");
            compare(apply.enabled, true, "accent-only mode does not require a tint draft");
            keyClick(Qt.Key_Space);
            flush();
            compare(config.customAccent, "#2B7BA5");
            compare(config.customTint, previousTint);
            compare(String(config.paper).toLowerCase(), config.lightPalettes.Mint.paper.toLowerCase());
            compare(String(config.card).toLowerCase(), config.lightPalettes.Mint.card.toLowerCase());
            const live = findChild(studio, "liveThemePreview");
            compare(live.sampleTheme.accentMode, "custom");
            compare(live.sampleTheme.berry, config.berry);

            focusStudioControl("themeColorMode");
            mouseClick(picker, picker.width * 5 / 6, picker.height / 2);
            compare(studio.colorMode, "both");
            compare(tint.enabled, true);
            focusStudioControl("customAccentField").text = "#996655";
            tint.text = "#f0bbee";
            focusStudioControl("applyCustomColors");
            keyClick(Qt.Key_Space);
            flush();
            compare(config.customColorsEnabled, true);
            compare(config.customTint, "#F0BBEE");
            verify(String(config.paper).toLowerCase() !== config.lightPalettes.Mint.paper.toLowerCase());
            focusStudioControl("themeColorMode");
            mouseClick(picker, picker.width / 6, picker.height / 2);
            flush();
            compare(config.accentMode, "palette");
            compare(config.customColorsEnabled, false);
            compare(String(config.berry).toLowerCase(), config.lightPalettes.Mint.berry.toLowerCase());
        }
        function test_studio_full_hex_validation_and_unsaved_day_night_previews() {
            root.showStudio = true;
            config.applyOptions(config.normalized({appearanceMode: "light", animationsEnabled: false}));
            const input = focusStudioControl("customAccentField");
            const tint = findChild(studio, "customTintField");
            const apply = findChild(studio, "applyCustomColors");
            input.text = "#12345678";
            tint.text = "#ABCDEF";
            compare(input.text, "#12345678", "invalid long colours stay intact for correction");
            compare(apply.enabled, false);
            keyClick(Qt.Key_Return);
            compare(store.writeCount, 0);
            input.text = "  #ABCDEF  ";
            tint.text = " #bbccdd ";
            compare(apply.enabled, true);
            focusStudioControl("themeColorPreviewToggle");
            keyClick(Qt.Key_Space);
            tryVerify(() => findChild(studio, "themeLightColorPreview") !== null);
            const light = findChild(studio, "themeLightColorPreview");
            const dark = findChild(studio, "themeDarkColorPreview");
            verify(light.contrastRatio >= 4.5);
            verify(dark.contrastRatio >= 4.5);
            compare(store.writeCount, 0, "opening draft previews does not save the colours");
            compare(config.customAccent, defaultAccent);
            focusStudioControl("applyCustomColors");
            keyClick(Qt.Key_Space);
            compare(config.editingOptions.customColorsEnabled, true, "two HEX fields work directly from palette mode");
            flush();
            compare(config.customAccent, "#ABCDEF");
            compare(config.customTint, "#BBCCDD");
            compare(studio.colorMode, "both");
            compare(light.colors.accent, config.palette.berry);
        }
        function test_studio_narrow_controls_and_swatches_use_real_keyboard_targets() {
            root.showStudio = true;
            studioViewport.width = 300;
            studioViewport.height = 240;
            wait(20);
            for (const name of ["themeColorMode", "customAccentField", "applyCustomColors", "themeAccentSwatch_장미",
                                "themeAccentSwatch_바다", "themeAccentSwatch_흑연", "themeColorPreviewToggle"]) {
                const item = focusStudioControl(name);
                const pos = item.mapToItem(studioViewport, 0, 0);
                verify(item.height >= 48 && item.width >= 48, name + " has a touch target");
                verify(pos.x >= 0 && pos.x + item.width <= studioViewport.width + 1, name + " fits at 300px");
                verify(pos.y >= 0 && pos.y + item.height <= studioViewport.height + 1, name + " is revealed by keyboard focus");
            }
            focusStudioControl("themeAccentSwatch_바다");
            keyClick(Qt.Key_Space);
            compare(config.editingOptions.customAccent, "#3978BA");
            compare(config.editingOptions.accentMode, "custom");
            compare(config.editingOptions.customColorsEnabled, false);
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
    }
}
