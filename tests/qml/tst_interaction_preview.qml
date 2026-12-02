// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 800
    height: 600
    TestTheme { id: theme }
    Shell.InteractionPreview {
        id: preview
        theme: theme
        width: 760
        height: implicitHeight
    }
    SignalSpy { id: clicked; signalName: "clicked" }
    TestCase {
        name: "InteractionPreview"
        when: windowShown
        function init() {
            preview.width = 760;
            theme.appearanceMode = "light";
            theme.flavour = "Strawberry";
            theme.animationsEnabled = false;
            theme.reducedMotion = true;
            preview.forceActiveFocus();
            waitForPolish(preview);
            clicked.target = findChild(preview, "appearancePreviewButton");
            clicked.clear();
        }
        function settingsSnapshot() {
            return JSON.stringify({flavour: theme.flavour, mode: theme.appearanceMode,
                material: theme.material, font: theme.fontChoice, animated: theme.animationsEnabled,
                reduced: theme.reducedMotion, speed: theme.speed,
                strength: theme.motionStrength, distance: theme.motionDistance});
        }
        function test_real_button_uses_current_palette_without_changing_settings_data() {
            const rows = [];
            for (const flavour of theme.flavours) {
                rows.push({tag: flavour, flavour: flavour, mode: "light"});
                rows.push({tag: flavour + "Dark", flavour: flavour, mode: "dark"});
            }
            return rows;
        }
        function test_real_button_uses_current_palette_without_changing_settings(data) {
            theme.flavour = data.flavour;
            theme.appearanceMode = data.mode;
            const button = clicked.target;
            verify(button !== null);
            compare(button.theme.palette, theme.palette);
            compare(preview.color, theme.card);
            compare(button.background.foreground, theme.paper);
            verify(button.width >= 48 && button.height >= 48);
            const before = settingsSnapshot();
            mouseClick(button);
            compare(clicked.count, 1);
            compare(settingsSnapshot(), before, "trying a button does not apply a new setting");
        }
        function test_narrow_preview_keeps_the_button_inside_the_card() {
            preview.width = 320;
            waitForPolish(preview);
            const button = clicked.target;
            tryVerify(function() {
                const top = button.mapToItem(preview, 0, 0);
                const bottom = button.mapToItem(preview, button.width, button.height);
                return top.x >= 0 && top.y >= 0 && bottom.x <= preview.width && bottom.y <= preview.height;
            }, 1000, "the wrapped text and button fit after layout settles");
            verify(button.width >= 48 && button.height >= 48);
            const before = settingsSnapshot();
            mouseClick(button);
            compare(clicked.count, 1);
            compare(settingsSnapshot(), before);
        }
        function test_keyboard_focus_is_visible_and_space_does_not_change_settings() {
            const button = clicked.target;
            const before = settingsSnapshot();
            button.forceActiveFocus(Qt.TabFocusReason);
            verify(button.visualFocus);
            verify(button.background.keyboardFocus);
            compare(button.background.foreground, theme.paper, "strong button stays legible under focus");
            keyClick(Qt.Key_Space);
            compare(clicked.count, 1);
            compare(settingsSnapshot(), before);
        }
    }
}
