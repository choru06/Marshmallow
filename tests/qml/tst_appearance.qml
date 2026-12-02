// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 800
    height: 1800
    TestTheme { id: theme }
    Shell.AppearanceSettings {
        id: settings
        theme: theme
        width: 760
        height: implicitHeight
    }
    TestCase {
        name: "AppearanceSettings"
        when: windowShown
        function init() {
            settings.width = 760;
            theme.appearanceMode = "light";
            theme.flavour = "Strawberry";
            theme.animationsEnabled = false;
            waitForPolish(settings);
        }
        function test_preview_uses_the_selected_palette_data() {
            const rows = [];
            for (const flavour of theme.flavours) {
                rows.push({tag: flavour, flavour: flavour, mode: "light"});
                rows.push({tag: flavour + "Dark", flavour: flavour, mode: "dark"});
            }
            return rows;
        }
        function test_preview_uses_the_selected_palette(data) {
            theme.flavour = data.flavour;
            theme.appearanceMode = data.mode;
            const button = findChild(settings, "appearancePreviewButton");
            verify(button !== null);
            compare(button.theme.palette, theme.palette);
            compare(button.background.foreground, theme.paper);
            verify(button.width >= 48 && button.height >= 48);
            mouseClick(button);
            compare(theme.flavour, data.flavour, "preview does not change settings");
        }
        function test_narrow_settings_stack_without_horizontal_overflow() {
            settings.width = 320;
            waitForPolish(settings);
            compare(settings.columns, 1);
            const button = findChild(settings, "appearancePreviewButton");
            const corner = button.mapToItem(settings, button.width, button.height);
            verify(corner.x <= settings.width, "preview button stays inside the narrow sheet");
            for (const name of theme.flavours) {
                const swatch = findChild(settings, "colour" + name);
                verify(swatch.width >= 48 && swatch.height >= 48);
                verify(swatch.mapToItem(settings, swatch.width, 0).x <= settings.width + 1);
            }
        }
        function test_palette_choice_updates_preview_immediately() {
            const mint = findChild(settings, "colourMint");
            verify(mint !== null);
            mouseClick(mint);
            compare(theme.flavour, "Mint");
            const button = findChild(settings, "appearancePreviewButton");
            compare(String(button.theme.berry).toLowerCase(), theme.palettes.Mint.berry.toLowerCase());
        }
        function test_keyboard_focus_is_visible_on_palette_choice() {
            const lavender = findChild(settings, "colourLavender");
            lavender.forceActiveFocus(Qt.TabFocusReason);
            verify(lavender.visualFocus);
            compare(lavender.background.border.width, 2);
        }
    }
}
