// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 480
    height: 300
    EverydayTheme {
        id: theme
        property bool highContrast: false
        property string graphicsQuality: "balanced"
        property int glossStrength: 60
        property int textureStrength: 45
        property bool reduceTransparency: false
    }
    Item {
        id: host
        anchors.fill: parent
        LayoutMirroring.childrenInherit: true
        Shell.LevelBar {
            id: bar
            x: 20; y: 20; width: 400
            theme: theme
            label: "음량"
            symbol: "speaker"
            level: 30
        }
    }
    SignalSpy { id: writes; target: bar; signalName: "settled" }
    TestCase {
        name: "LevelBarCancellation"
        when: windowShown
        function init() {
            failOnWarning(/.*/);
            host.enabled = true;
            host.visible = true;
            theme.highContrast = false;
            theme.graphicsQuality = "balanced";
            theme.glossStrength = 60;
            theme.textureStrength = 45;
            theme.reduceTransparency = false;
            theme.motionEnabled = false;
            theme.reducedMotion = true;
            theme.travel = 0;
            theme.fades = false;
            host.LayoutMirroring.enabled = false;
            bar.label = "음량";
            bar.adaptiveLabel = false;
            bar.width = 400;
            root.forceActiveFocus(Qt.OtherFocusReason);
            bar.level = 30;
            bar.resetTarget();
            writes.clear();
        }
        function test_fill_represents_exact_amount_even_at_zero_and_near_zero() {
            const fill = findChild(bar, "levelFill");
            verify(fill !== null);
            for (const percent of [0, 1, 5, 10, 50, 100]) {
                bar.level = percent;
                fuzzyCompare(fill.width, bar.width * percent / 100, 0.01);
                compare(fill.visible, percent > 0);
                verify(fill.radius <= fill.width / 2);
                verify(fill.radius <= fill.height / 2);
                compare(bar.Accessible.description, percent + "%");
                compare(bar.height, 48);
            }
            compare(writes.count, 0, "device updates never write back");
        }
        function test_grip_does_not_cover_the_numeric_readout() {
            const grip = findChild(bar, "grip");
            const reading = findChild(bar, "levelValueLabel");
            verify(grip !== null && reading !== null);
            bar.level = 50;
            compare(grip.visible, true);
            for (let percent = 50; percent <= 100; ++percent) {
                bar.level = percent;
                if (grip.visible)
                    verify(grip.x + grip.width + 6 <= reading.x
                        || grip.x >= reading.x + reading.width + 6, "grip overlaps " + percent + "%");
            }
            bar.adaptiveLabel = true;
            bar.width = 240;
            tryCompare(bar, "stackedLabel", true);
            tryCompare(grip, "visible", true);
            compare(writes.count, 0);
        }
        function test_large_readout_uses_distinct_header_lines_and_fixed_track() {
            const caption = findChild(bar, "levelCaption");
            const reading = findChild(bar, "levelValueLabel");
            const fill = findChild(bar, "levelFill");
            bar.label = "아주 긴 오디오 출력 장치 음량";
            bar.width = 120;
            for (const mirrored of [false,true]) {
                host.LayoutMirroring.enabled = mirrored;
                tryCompare(bar, "separateReadout", true);
                verify(caption.y + caption.height <= reading.y);
                verify(reading.y + reading.height <= bar.headerHeight);
                verify(reading.x >= 0 && reading.x + reading.width <= bar.width);
                fuzzyCompare(fill.height, 48, 0.01);
                mouseClick(bar, 60, Math.floor(reading.y + reading.height/2));
                compare(writes.count,0);
            }
            bar.label = "음량";
        }
        function test_syrup_finish_preserves_accessibility_and_graphics_settings() {
            const fill = findChild(bar, "levelFill");
            bar.level = 50;
            compare(fill.syrupFinish, true);
            verify(fill.syrupEdgeFraction * fill.height <= 5.001);
            compare(fill.gradient.stops[1].color, fill.color);
            compare(fill.gradient.stops[2].color, fill.color);
            theme.highContrast = true;
            compare(fill.syrupFinish, false);
            theme.highContrast = false;
            theme.reduceTransparency = true;
            compare(fill.syrupFinish, false);
            theme.reduceTransparency = false;
            theme.graphicsQuality = "simple";
            compare(fill.syrupFinish, false);
            theme.graphicsQuality = "balanced";
            compare(fill.syrupFinish, true);
            theme.glossStrength = 0;
            theme.textureStrength = 0;
            compare(fill.syrupFinish, false);
            theme.glossStrength = 60;
            theme.textureStrength = 45;
            bar.forceActiveFocus(Qt.TabFocusReason);
            tryCompare(bar, "visualFocus", true);
            compare(fill.syrupFinish, false);
            bar.level = 0;
            compare(fill.visible, false);
            compare(writes.count, 0);
        }
        function test_mirrored_fill_and_input_agree() {
            host.LayoutMirroring.enabled = true;
            tryCompare(bar, "mirrored", true);
            const fill = findChild(bar, "levelFill");
            const grip = findChild(bar, "grip");
            for (const amount of [0, 1, 50, 100]) {
                bar.level = amount;
                fuzzyCompare(fill.width, bar.width * amount / 100, 0.01);
                fuzzyCompare(fill.x, bar.width - fill.width, 0.01);
                if (grip.visible) fuzzyCompare(grip.x, fill.x + 9, 0.01);
            }
            bar.level = 30;
            mouseClick(bar, 100, bar.height / 2);
            compare(writes.count, 1);
            compare(writes.signalArguments[0][0], 75);
            host.LayoutMirroring.enabled = false;
            tryCompare(bar, "mirrored", false);
        }
        function test_high_resolution_wheel_crosses_notch_exactly_once() {
            const x = Math.round(bar.width * 0.7);
            const y = bar.height / 2;
            for (const direction of [1, -1]) {
                const value = bar.value;
                writes.clear();
                for (let i = 0; i < 5; ++i)
                    mouseWheel(bar, x, y, 0, direction * 20);
                compare(bar.value, value);
                compare(writes.count, 0);
                mouseWheel(bar, x, y, 0, direction * 20);
                compare(bar.value, value + direction * bar.stepSize);
                compare(writes.count, 1);
                compare(bar.wheelRemainder, 0);
            }
        }
        function test_wheel_remainder_is_retired_on_session_end_and_device_switch() {
            const x=Math.round(bar.width*0.7),y=bar.height/2;
            mouseWheel(bar,x,y,0,60);
            compare(bar.wheelRemainder,60);
            tryCompare(bar,"wheelRemainder",0,1000);
            mouseWheel(bar,x,y,0,60);
            compare(writes.count,0);
            const a={},b={};
            const sample={angleDelta:Qt.point(0,0),pixelDelta:Qt.point(0,20),
                modifiers:Qt.NoModifier,buttons:Qt.NoButton,inverted:false,accepted:false};
            bar.handleWheel(sample,a);
            compare(bar.wheelRemainder,20);
            bar.handleWheel(sample,b);
            compare(bar.wheelRemainder,20);
            compare(writes.count,0);
            bar.handleWheel(sample,b);
            compare(writes.count,1);
        }
        function test_wheel_endpoints_retire_outward_debt() {
            const device={};
            for (const direction of [-1,1]) for (const pixel of [false,true]) {
                const endpoint=direction>0?100:0, notch=pixel?40:120;
                bar.level=endpoint;
                bar.resetTarget();
                writes.clear();
                const send=delta=>bar.handleWheel({angleDelta:Qt.point(0,pixel?0:delta),
                    pixelDelta:Qt.point(0,pixel?delta:0),modifiers:Qt.NoModifier,
                    buttons:Qt.NoButton,inverted:false,accepted:false},device);
                send(direction*(notch-1));
                compare(bar.wheelRemainder,0);
                compare(writes.count,0);
                send(-direction*notch/2);
                compare(bar.value,endpoint);
                send(-direction*notch/2);
                compare(bar.value,endpoint-direction*bar.stepSize);
                compare(writes.count,1);
                send(direction*(notch+notch/4));
                compare(bar.value,endpoint);
                compare(bar.wheelRemainder,0);
                send(-direction*notch);
                compare(bar.value,endpoint-direction*bar.stepSize);
                compare(writes.count,3);
            }
        }
        function test_contact_owns_keyboard_wheel_and_direct_paint() {
            const fill = findChild(bar, "levelFill");
            bar.wheelRemainder = 60;
            mousePress(bar, 280, bar.height / 2);
            verify(bar.held);
            compare(bar.wheelRemainder, 0);
            const value = bar.value;
            keyClick(Qt.Key_End);
            keyClick(Qt.Key_Left);
            bar.stepBy(1);
            compare(bar.value, value);
            compare(writes.count, 0);
            fuzzyCompare(fill.width, bar.width * bar.position, 0.01);
            bar.width = 360;
            fuzzyCompare(fill.width, bar.width * bar.position, 0.01);
            bar.cancelGesture();
            mouseRelease(bar, 280, bar.height / 2);
            compare(writes.count, 0);
        }
        function test_hidden_control_retires_grip_animation_even_during_release() {
            theme.reducedMotion = false;
            theme.motionEnabled = true;
            theme.travel = 12;
            theme.fades = true;
            const grip = findChild(bar, "grip");
            mousePress(bar, 280, bar.height / 2);
            tryVerify(() => grip.height > 20.1);
            mouseRelease(bar, 280, bar.height / 2);
            host.visible = false;
            tryCompare(grip, "settling", false);
            compare(grip.paintedHeight, 20);
            compare(grip.height, 20);
            host.visible = true;
            wait(80);
            compare(grip.height, 20);
            compare(grip.settling, false);
        }
        function test_resize_retires_drag_even_if_readout_mode_does_not_change() {
            mousePress(bar, 280, bar.height / 2);
            verify(bar.held);
            bar.width = 390;
            tryCompare(bar, "held", false);
            compare(bar.value, bar.level);
            mouseMove(bar, 360, bar.height / 2);
            mouseRelease(bar, 360, bar.height / 2);
            wait(180);
            compare(writes.count, 0);
            mouseClick(bar, 273, bar.height / 2);
            compare(writes.count, 1);
            compare(writes.signalArguments[0][0], 70);
        }
        function test_external_reading_during_contact_updates_write_baseline_not_preview() {
            // A track click at the already displayed value is still an
            // explicit choice if the device changes before release.
            bar.adaptiveLabel = true;
            bar.width = 240;
            tryCompare(bar, "stackedLabel", true);
            const x = bar.width * 0.30, y = bar.height - 24;
            mousePress(bar, x, y);
            verify(bar.held);
            fuzzyCompare(bar.value, 30, 0.01);
            bar.level = 70;
            compare(bar.sent, 70);
            fuzzyCompare(bar.value, 30, 0.01);
            compare(writes.count, 0);
            mouseRelease(bar, x, y);
            compare(writes.count, 1);
            compare(writes.signalArguments[0][0], 30);
            bar.level = 30;
            compare(bar.awaitingEcho, false);
            compare(bar.value, 30);
        }
        function test_acknowledgements_during_contact_preserve_preview() {
            mousePress(bar, 280, bar.height / 2);
            mouseMove(bar, 320, bar.height / 2, 10);
            tryVerify(() => writes.count > 0, 1000);
            const amount = writes.signalArguments[writes.count - 1][0];
            const preview = bar.value;
            bar.level = amount;
            compare(bar.awaitingEcho, false);
            compare(bar.value, preview);
            mouseRelease(bar, 320, bar.height / 2);
            compare(bar.held, false);
            compare(bar.awaitingEcho, false);
            compare(bar.value, bar.level);
        }
        function test_arrow_key_target_replacement_is_not_a_native_write() {
            bar.targetKey = "first";
            bar.forceActiveFocus(Qt.TabFocusReason);
            let changed = false;
            const replace = () => {
                if (changed) return;
                changed = true;
                bar.targetKey = "second";
                bar.level = 60;
            };
            bar.valueChanged.connect(replace);
            try {
                keyClick(Qt.Key_Right);
            } finally {
                bar.valueChanged.disconnect(replace);
            }
            verify(changed);
            compare(writes.count, 0);
            compare(bar.value, 60);
            keyClick(Qt.Key_Right, Qt.ControlModifier);
            compare(writes.count, 0);
            keyClick(Qt.Key_Right);
            compare(writes.count, 1);
            compare(writes.signalArguments[0][0], 65);
            host.LayoutMirroring.enabled = true;
            tryCompare(bar, "mirrored", true);
            keyClick(Qt.Key_Right);
            compare(writes.count, 2);
            compare(writes.signalArguments[1][0], 60);
        }
        function test_terminal_write_target_replacement_data() {
            return [{tag:"sent", property:"sent"}, {tag:"echo", property:"echo"}, {tag:"value", property:"value"}];
        }
        function test_terminal_write_target_replacement(data) {
            bar.targetKey = "first";
            let changed = false;
            const replace = () => {
                if (changed) return;
                changed = true;
                bar.targetKey = "second";
                bar.level = 60;
                bar.targetKey = "first";
                bar.level = 30;
            };
            const signal = data.property === "sent" ? bar.sentChanged
                : data.property === "echo" ? bar.unconfirmedChanged : bar.valueChanged;
            signal.connect(replace);
            try {
                bar.stepBy(1);
            } finally {
                signal.disconnect(replace);
            }
            verify(changed);
            compare(writes.count, 0);
            compare(bar.awaitingEcho, false);
            compare(bar.sent, 30);
            compare(bar.value, 30);
            bar.stepBy(1);
            compare(writes.count, 1);
            compare(writes.signalArguments[0][0], 35);
        }
        function test_mouse_press_target_change_cannot_restart_drag_timer() {
            bar.targetKey = "first";
            let changed = false;
            const replace = () => {
                if (changed) return;
                changed = true;
                bar.targetKey = "second";
                bar.level = 60;
            };
            bar.heldChanged.connect(replace);
            try {
                mousePress(bar, 300, bar.height / 2);
                mouseMove(bar, 340, bar.height / 2);
                mouseRelease(bar, 340, bar.height / 2);
            } finally {
                bar.heldChanged.disconnect(replace);
            }
            verify(changed);
            wait(180);
            compare(writes.count, 0);
            compare(bar.held, false);
            compare(bar.value, 60);
            mouseClick(bar, 280, bar.height / 2);
            compare(writes.count, 1);
            compare(writes.signalArguments[0][0], 70);
        }
        function test_interrupted_track_press_data() {
            return [{tag: "disabled", property: "enabled"}, {tag: "hidden", property: "visible"}];
        }
        function test_interrupted_track_press(data) {
            mousePress(bar, 300, bar.height / 2);
            verify(bar.held);
            verify(bar.value > bar.level);
            compare(writes.count, 0);
            host[data.property] = false;
            tryCompare(bar, "held", false);
            compare(bar.value, 30);
            compare(writes.count, 0, "cancellation never commits the preview");
            host[data.property] = true;
            mouseRelease(bar, 300, bar.height / 2);
            wait(180);
            compare(writes.count, 0, "old release cannot commit");
            mouseClick(bar, 280, bar.height / 2);
            compare(writes.count, 1, "a fresh gesture works");
            compare(writes.signalArguments[0][0], 70);
        }
        function test_cancel_stops_drag_timer_but_keeps_already_sent_writes() {
            mousePress(bar, 240, bar.height / 2);
            mouseMove(bar, 280, bar.height / 2, 10);
            tryVerify(() => writes.count > 0, 1000);
            const count = writes.count;
            // The service has observed the earlier write; cancel must not
            // send either a final preview or a rollback command.
            bar.level = writes.signalArguments[count - 1][0];
            mouseMove(bar, 340, bar.height / 2, 10);
            bar.cancelGesture();
            compare(bar.held, false);
            compare(bar.value, bar.level);
            mouseRelease(bar, 340, bar.height / 2);
            wait(200);
            compare(writes.count, count);
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Left);
            compare(writes.count, count + 1);
        }
    }
}
