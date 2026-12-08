// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell

Item {
    id: root
    width: 500
    height: 300
    property bool rtl: false
    property bool held: false
    LayoutMirroring.enabled: rtl
    LayoutMirroring.childrenInherit: true
    Shell.Config { id: config }
    Shell.AdjustRow {
        id: row
        x: 20; y: 20; width: 440
        theme: config
        title: "크기"; keyName: "foam"
        minimum: 0; maximum: 100; increment: 1
        value: 50
        onSettled: amount => value = amount
    }
    SignalSpy { id: commits; target: row; signalName: "settled" }
    TestCase {
        name: "SugarDial"
        when: windowShown
        function init() {
            failOnWarning(/.?/);
            TestFileStore.reset();
            root.rtl = false;
            row.visible = true; row.enabled = true; row.width = 440; row.value = 50;
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: false,
                motionStrength: 1, graphicsQuality: "balanced", glossStrength: 60, textureStrength: 45}));
            tryCompare(config, "savingSettings", false);
            mouseMove(root, 490, 290);
            commits.clear();
        }
        function cleanup() {
            if (root.held) mouseRelease(root, 490, 290);
            root.held = false;
        }
        function part(name) {
            const item = findChild(row, "foam" + name);
            verify(item !== null, name);
            return item;
        }
        function checkRail() {
            const slider = part("Slider"), handle = part("Handle"), rail = part("Rail"), fill = part("Fill");
            const thumbCenter = handle.x + handle.width / 2;
            const fillEdge = rail.x + (slider.mirrored ? fill.x : fill.x + fill.width);
            fuzzyCompare(fillEdge, thumbCenter, 0.01);
            compare(handle.width, 28);
            verify(slider.height >= 48);
        }
        function test_contact_deforms_paint_without_moving_input() {
            const slider = part("Slider"), handle = part("Handle");
            checkRail();
            root.held = true;
            mousePress(slider, slider.width / 2, slider.height / 2);
            tryVerify(() => handle.scaleX > 1.01);
            const x = handle.x;
            wait(150);
            fuzzyCompare(handle.x, x, 0.01);
            fuzzyCompare(handle.scaleX * handle.scaleY, 1, 0.001);
            checkRail();
            compare(commits.count, 0);
            mouseMove(slider, slider.width - 2, slider.height / 2, 20);
            checkRail();
            compare(commits.count, 0);
            mouseRelease(slider, slider.width - 2, slider.height / 2);
            root.held = false;
            tryCompare(row, "value", 100);
            compare(commits.count, 1);
            tryCompare(handle, "scaleX", 1, 2000);
            checkRail();
        }
        function test_rtl_min_max_and_resize() {
            const slider = part("Slider");
            root.rtl = true;
            tryCompare(slider, "mirrored", true);
            for (const value of [0, 17, 50, 100]) {
                row.value = value;
                checkRail();
            }
            row.width = 300;
            wait(20);
            checkRail();
            row.width = 440;
            mouseClick(slider, slider.width - 2, slider.height / 2);
            tryCompare(row, "value", 0);
        }
        function test_accessibility_and_hidden_contact() {
            const slider = part("Slider"), handle = part("Handle"), rim = part("FoamRim");
            root.held = true;
            mousePress(slider, slider.width / 2, slider.height / 2);
            tryVerify(() => handle.scaleX > 1.01);
            config.applyOptions({reducedMotion: true, highContrast: true});
            tryCompare(config, "savingSettings", false);
            tryCompare(handle, "scaleX", 1);
            compare(handle.scaleY, 1);
            compare(rim.visible, false);
            row.visible = false;
            mouseRelease(slider, slider.width - 2, slider.height / 2);
            root.held = false;
            wait(40);
            compare(commits.count, 0);
            row.visible = true;
            tryCompare(slider, "value", 50);
            checkRail();
        }
        function test_keyboard_focus_keeps_the_same_value_plane() {
            const slider = part("Slider"), handle = part("Handle");
            const x = handle.x;
            slider.forceActiveFocus(Qt.TabFocusReason);
            fuzzyCompare(handle.x, x, 0.01);
            compare(handle.scaleX, 1);
            keyClick(Qt.Key_Right);
            tryCompare(row, "value", 51);
            checkRail();
            compare(commits.count, 1);
        }
        function test_finish_preferences() {
            const rim = part("FoamRim");
            compare(rim.visible, true);
            config.applyOptions({glossStrength: 0, textureStrength: 0});
            tryCompare(rim, "visible", false);
            config.applyOptions({glossStrength: 60, textureStrength: 45, graphicsQuality: "simple"});
            tryCompare(rim, "visible", false);
            config.applyOptions({graphicsQuality: "balanced", reduceTransparency: true});
            tryCompare(rim, "visible", false);
        }
    }
}
