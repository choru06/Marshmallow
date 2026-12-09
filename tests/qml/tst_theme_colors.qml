// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/ThemeCatalog.js" as Catalog

Item {
    id: root
    width: 820
    height: 1200
    Shell.Config { id: config }
    Shell.FocusScrollView {
        id: studioViewport
        width: 780
        height: 1100
        Shell.ThemeStudio { id: studio; theme: config; width: studioViewport.availableWidth; mode: "mix" }
    }
    Component {
        id: appearanceComponent
        Shell.AppearanceSettings { theme: config; width: 760 }
    }

    TestCase {
        name: "ThemeColorStudio"
        when: windowShown
        readonly property var store: findChild(config, "settingsStore")
        readonly property string defaultAccent: config.normalized({}).customAccent

        function init() {
            failOnWarning(/.*/);
            root.forceActiveFocus();
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.settingsWritable = true;
            config.applyOptions(config.normalized({appearanceMode: "light", animationsEnabled: false}));
            config.settingsMessage = "";
            store.writeCount = 0;
            store.persistedText = "";
            studio.mode = "mix";
            studio.colorComparisonOpen = false;
            studio.readabilityOpen = false;
            if (config.themeComposition.draft) config.discardThemeComposition();
            studio.hexOpen = false;
            studio.syncColorFields(true);
            studioViewport.width = 780;
            studioViewport.height = 1100;
            studioViewport.scrollToTop();
            wait(20);
        }
        function flush() {
            for (let index = 0; index < 4 && (config.pendingOptions || config.queuedOptions); index++) {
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
        function openHexFields() {
            focusStudioControl("themeHexToggle");
            keyClick(Qt.Key_Space);
            tryCompare(findChild(studio, "customAccentField"), "visible", true);
        }
        function test_main_appearance_has_one_color_editor() {
            const appearance = createTemporaryObject(appearanceComponent, root);
            verify(appearance !== null);
            verify(findChild(appearance, "themeStudio") !== null);
            compare(findChild(appearance, "accentSettings"), null, "the standalone editor is not duplicated below the studio");
        }
        function test_studio_modes_share_fields_and_preserve_background_for_accent_only() {
            config.applyOptions(config.normalized({appearanceMode: "light", flavour: "Mint", animationsEnabled: false}));
            const picker = focusStudioControl("themeColorMode");
            mouseClick(picker, picker.width / 2, picker.height / 2);
            compare(config.editingOptions.accentMode, "custom");
            compare(config.editingOptions.customColorsEnabled, false);
            openHexFields();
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
            compare(live.sampleTheme.colorMode, "accent");
            compare(live.sampleTheme.berry, config.berry);

            focusStudioControl("themeColorMode");
            mouseClick(picker, picker.width * 5 / 6, picker.height / 2);
            compare(studio.colorMode, "custom");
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
            compare(String(config.paper).toLowerCase(), config.lightPalettes.Mint.paper.toLowerCase());
            compare(String(config.berry).toLowerCase(), config.palette.berry.toLowerCase());
            verify(Catalog.contrast(config.palette.berry,config.palette.tint) >= 4.5);
        }
        function test_readability_report_matches_palette_and_staged_material() {
            config.applyOptions(config.normalized({appearanceMode:"light",animationsEnabled:false,
                material:"milk",colorMode:"palette",flavour:"Mint"}));
            verify(studio.beginRecipeDraft());
            verify(studio.editRole("dock","glass"));
            studio.readabilityOpen = true;
            const loader = findChild(studio,"themeReadabilityLoader");
            tryVerify(() => loader.item !== null);
            const light = findChild(loader.item,"themeReadability_light");
            const dark = findChild(loader.item,"themeReadability_dark");
            verify(light && dark);
            compare(light.report.target,4.5);
            verify(light.report.pass && dark.report.pass);
            compare(loader.item.ratioText(4.49),"4.4:1");
            compare(config.surfaceMaterials.dock,"inherit");
            compare(store.writeCount,0);
            const specimen = findChild(studio,"themeDraftPreview");
            compare(specimen.sampleTheme.berry,Qt.color(specimen.samplePalette.berry));
            verify(studio.applyRecipeDraft()); flush();
            compare(config.surfaceMaterials.dock,"glass");
            compare(config.berry,Qt.color(config.palette.berry));
            compare(config.secondary,Qt.color(config.palette.secondary));
            studio.readabilityOpen = false;
            tryCompare(loader,"item",null);
        }
        function test_studio_full_hex_validation_and_unsaved_day_night_previews() {
            config.applyOptions(config.normalized({appearanceMode: "light", animationsEnabled: false}));
            openHexFields();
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
            compare(studio.colorMode, "custom");
            compare(light.colors.accent, config.palette.berry);
        }
        function test_color_specimens_follow_live_text_scale_and_do_not_round_up() {
            const previous = config.textScale;
            try {
                studio.colorComparisonOpen = true;
                studioViewport.width = 420;
                const light = findChild(studio, "themeLightColorPreview");
                const grid = findChild(studio, "themeColorComparisonGrid");
                const heading = findChild(light,"accentPreviewHeadline");
                const selection = findChild(light,"accentPreviewSelectionInk");
                const action = findChild(light,"accentPreviewActionInk");
                const contrast = findChild(light,"accentPreviewContrast");
                tryVerify(() => light.visible);
                const priorWidth = light.minimumReadWidth;
                // At 1.5x the text can still fit below the preview's 132px
                // minimum, depending on the installed font metrics.
                config.textScale = 2;
                tryVerify(() => light.minimumReadWidth > priorWidth);
                tryCompare(grid,"columns",1);
                compare(heading.font.pixelSize,config.typeScale.body);
                compare(selection.font.pixelSize,config.typeScale.control);
                compare(action.font.pixelSize,config.typeScale.control);
                compare(contrast.font.pixelSize,config.typeScale.caption);
                compare(light.contrastText(4.49),"4.4");
                compare(light.contrastText(4.5),"4.5");
                verify(contrast.text.includes(light.contrastReadout));
                verify(light.Accessible.name.includes(light.contrastReadout));
                for (const label of [heading, selection, action, contrast]) {
                    verify(!label.truncated);
                    tryVerify(() => label.contentWidth <= label.width + 1, 5000,
                        label.objectName + " fits after the text scale layout update");
                }
                compare(store.writeCount,0);
            } finally {
                config.textScale = previous;
            }
        }
        function test_studio_narrow_controls_and_swatches_use_real_keyboard_targets() {
            studioViewport.width = 300;
            studioViewport.height = 240;
            wait(20);
            openHexFields();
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

    }
}
