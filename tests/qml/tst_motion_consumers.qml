// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell

Item {
    id: root
    width: 520
    height: 600
    property bool mouseHeld: false
    property bool touchHeld: false

    Shell.Config { id: theme }
    Shell.MotionStyle { id: motion; theme: theme; channel: "controls" }
    Column {
        id: controlsColumn
        x: 40
        y: 40
        width: 400
        spacing: 24
        Shell.TouchButton {
            id: button
            theme: theme
            width: 180
            height: 72
            hoverEnabled: true
            text: "누르기"
        }
        Shell.ListRow {
            id: row
            objectName: "motionToggle"
            theme: theme
            width: 400
            toggle: true
            text: "전환"
            onClicked: current = !current
        }
        Shell.Segmented {
            id: segmented
            theme: theme
            width: 400
            options: [["a", "첫째"], ["b", "둘째"], ["c", "셋째"]]
            current: "a"
            onChosen: value => current = value
        }
        Shell.LevelBar { id: level; theme: theme; width: 400; label: "음량"; symbol: "speaker"; level: 20 }
    }
    SignalSpy { id: clicks; target: button; signalName: "clicked" }
    SignalSpy { id: levels; target: level; signalName: "settled" }

    TestCase {
        name: "MotionConsumers"
        when: windowShown

        function init() {
            failOnWarning(/.?/);
            TestFileStore.reset();
            theme.applyOptions(theme.normalized({animationsEnabled: false}));
            button.enabled = true;
            button.visible = true;
            row.current = false;
            segmented.width = 400;
            segmented.visible = true;
            segmented.LayoutMirroring.enabled = false;
            segmented.current = "a";
            level.level = 20;
            mouseMove(root, root.width - 1, root.height - 1);
            wait(20);
            theme.applyOptions(theme.normalized({}));
            clicks.clear();
            levels.clear();
            wait(20);
        }

        function cleanup() {
            if (root.mouseHeld) mouseRelease(root, root.width - 1, root.height - 1);
            if (root.touchHeld) touchEvent(root).release(0, root, root.width - 1, root.height - 1).commit();
            root.mouseHeld = false;
            root.touchHeld = false;
            theme.setOption("animationsEnabled", false);
            settleSettings();
            wait(20);
        }

        function settleSettings() {
            wait(0);
            tryCompare(theme, "savingSettings", false);
        }

        function part(parent, name) {
            const result = findChild(parent, name);
            verify(result !== null, name);
            return result;
        }

        function pressButton() {
            settleSettings();
            root.mouseHeld = true;
            mousePress(button, 40, 36);
            wait(motion.duration("press") + 35);
        }

        function releaseButton(x, y) {
            mouseRelease(button, x === undefined ? 40 : x, y === undefined ? 36 : y);
            root.mouseHeld = false;
        }

        function longRelease() {
            theme.applyStyle("oneui");
            theme.applyDessert("mochi");
            theme.setMotionOption("speed", 0.5);
            theme.setMotionOption("controlsFactor", 2);
            settleSettings();
            verify(motion.duration("release") >= 1000, "uncapped test fixture retains a long real release");
        }

        function test_hidden_press_face_drops_inflight_paint_and_keeps_fixed_input() {
            longRelease();
            theme.setMotionOption("pressRipple", 1);
            settleSettings();
            const face = button.background;
            const pull = part(face, "pressPointerPull");
            const origin = button.mapToItem(root,0,0);
            pressButton();
            mouseMove(button,140,36,20);
            tryVerify(() => pull.offset.x > 0);
            releaseButton(140,36);
            wait(40);
            verify(face.pressure > 0.2);
            button.visible = false;
            verify(!face.paintActive && !face.animatePress);
            compare(face.pressure,0);
            compare(face.hoverPresence,0);
            compare(face.rippleRunning,false);
            compare(pull.activeMotion,false);
            compare(pull.holding,false);
            wait(80);
            button.visible = true;
            compare(face.pressure,0);
            compare(pull.offset.x,0);
            controlsColumn.forceLayout();
            verify(waitForRendering(button));
            compare(button.mapToItem(root,0,0),origin);
            const previousClicks = clicks.count;
            mouseClick(button, 40, 36);
            compare(clicks.count, previousClicks + 1);
        }
        function test_feedback_policy_disables_decoration_not_interaction() {
            theme.applyOptions(theme.normalized({material:"milk", animationsEnabled:true,
                reducedMotion:false, motionStrength:1, motionDistance:12, graphicsQuality:"balanced"}));
            theme.setMotionOption("pressRipple",1);
            settleSettings();
            const face = button.background;
            const rim = part(face,"pressTactileRim");
            pressButton();
            tryVerify(() => face.rimPress > 0.9);
            verify(rim.visible);
            theme.setOption("reduceTransparency",true);
            settleSettings();
            compare(face.decorativeFeedbackAllowed,false);
            compare(rim.visible,false);
            compare(face.rippleRunning,false);
            verify(face.animatePress, "reduce transparency does not disable spatial motion");
            releaseButton();
            compare(clicks.count,1);
            theme.setOption("reduceTransparency",false);
            theme.setOption("highContrast",true);
            settleSettings();
            compare(face.decorativeFeedbackAllowed,false);
            mouseClick(button);
            compare(clicks.count,2);
            theme.setOption("highContrast",false);
            theme.setOption("graphicsQuality","simple");
            settleSettings();
            compare(face.decorativeFeedbackAllowed,false);
            mouseClick(button);
            compare(clicks.count,3);
        }
        function test_profile_change_during_release_finishes_the_real_behavior() {
            longRelease();
            pressButton();
            mouseMove(button, 140, 48, 20);
            wait(20);
            const face = button.background;
            const pull = part(face, "pressPointerPull");
            verify(face.pressure > 0.95);
            verify(pull.offset.x > 0);
            releaseButton(140, 48);
            wait(40);
            verify(face.pressure > 0.2, "the release is still in flight");
            theme.applyDessert("sorbet");
            settleSettings();
            wait(20);
            fuzzyCompare(face.pressure, 0, 0.001);
            fuzzyCompare(face.contentOffsetX, 0, 0.001);
            fuzzyCompare(face.contentOffset, 0, 0.001);
            compare(pull.tracking, false);
            wait(120);
            fuzzyCompare(face.pressure, 0, 0.001, "the old animation cannot resume after the new recipe");
            compare(clicks.count, 1);
            mouseClick(button);
            compare(clicks.count, 2, "input remains usable after an interrupted release");
        }
        function test_recontact_preserves_live_rebound_and_fixed_input_plane() {
            longRelease();
            const face = button.background;
            const pull = part(face, "pressPointerPull");
            const origin = button.mapToItem(root, 0, 0);
            pressButton();
            mouseMove(button, 155, 36, 20);
            tryVerify(() => pull.offset.x > 1);
            releaseButton(155, 36);
            wait(30);
            verify(pull.offset.x > 0.5);
            root.mouseHeld = true;
            // A new contact at another location inherits the currently
            // painted offset, but stores its own ripple coordinates.
            mousePress(button, 110, 28);
            tryVerify(() => pull.tracking);
            verify(pull.contactAnchor.x > 0.2);
            fuzzyCompare(pull.offset.x, pull.contactAnchor.x, 0.05);
            fuzzyCompare(pull.contactPosition.x, 110 / button.width, 0.02);
            mouseMove(button, 25, 28, 20);
            tryVerify(() => pull.offset.x < 0);
            verify(Math.hypot(pull.offset.x,pull.offset.y) <= pull.limit + 0.001);
            compare(button.mapToItem(root,0,0),origin);
            compare(button.width,180);
            compare(button.height,72);
            releaseButton(25,28);
            compare(clicks.count,2);
            theme.setOption("reducedMotion",true);
            settleSettings();
            fuzzyCompare(pull.offset.x,0,0.001);
            fuzzyCompare(pull.offset.y,0,0.001);
            fuzzyCompare(pull.contactAnchor.x,0,0.001);
            wait(150);
            fuzzyCompare(pull.offset.x,0,0.001);
            mouseClick(button);
            compare(clicks.count,3);
        }
        function test_integrated_controls_settle_together_when_motion_is_disabled() {
            theme.applyOptions(theme.normalized({material:"milk", animationsEnabled:true,
                reducedMotion:false, motionDessert:"jelly", motionStrength:1,
                motionDistance:12, glossStrength:60, textureStrength:45}));
            longRelease();
            const face = button.background;
            const pull = part(face,"pressPointerPull");
            const rim = part(face,"pressTactileRim");
            const knob = part(row,"motionToggleKnob");
            const knobFace = part(row,"motionToggleKnobFace");
            const fill = part(level,"levelFill");
            const origin = button.mapToItem(root,0,0);
            const sliderWidth = level.background.width;
            level.level = 0;
            tryCompare(fill,"width",0,2000);
            level.level = 1;
            tryVerify(() => fill.targetWidth > 0 && fill.targetWidth < fill.height);
            pressButton();
            mouseMove(button,140,36,20);
            tryVerify(() => pull.offset.x > 0);
            tryVerify(() => rim.visible);
            row.current = true;
            level.level = 100;
            theme.setOption("reducedMotion",true);
            settleSettings();
            wait(20);
            compare(rim.visible,false);
            fuzzyCompare(pull.offset.x,0,0.001);
            fuzzyCompare(face.contentOffset,0,0.001);
            compare(knob.elastic,false);
            fuzzyCompare(knobFace.width,24,0.001);
            fuzzyCompare(knobFace.height,24,0.001);
            fuzzyCompare(fill.width,sliderWidth,0.01);
            compare(button.mapToItem(root,0,0),origin);
            verify(button.down);
            compare(clicks.count,0);
            compare(levels.count,0);
            releaseButton(140,36);
            compare(clicks.count,1);
        }
        function test_segment_indicator_stretches_then_obeys_reduced_motion() {
            longRelease();
            const indicator = part(segmented, "segmentedIndicator");
            const before = indicator.mapToItem(segmented, 0, 0);
            segmented.current = "c";
            tryVerify(() => indicator.mapToItem(segmented, indicator.width, 0).x
                           - indicator.mapToItem(segmented, 0, 0).x > indicator.width + 0.5);
            verify(indicator.mapToItem(segmented, 0, 0).x > before.x);
            theme.setOption("reducedMotion", true);
            settleSettings();
            fuzzyCompare(indicator.mapToItem(segmented, 0, 0).x, indicator.targetX, 0.01);
            fuzzyCompare(indicator.mapToItem(segmented, indicator.width, 0).x
                         - indicator.mapToItem(segmented, 0, 0).x, indicator.width, 0.01);
        }

        function test_tactile_light_follows_the_real_button_without_moving_its_hit_area() {
            const face = button.background;
            const rim = part(face, "pressTactileRim");
            const origin = button.mapToItem(root, 0, 0);
            compare(rim.visible, false);
            theme.setOption("reducedMotion", true);
            settleSettings();
            theme.setOption("reducedMotion", false);
            settleSettings();
            mouseMove(button, 40, 36);
            tryVerify(() => face.rimLift > 0.9, 2000, "hover lighting recovers without a new press");
            compare(rim.visible, true);
            pressButton();
            tryVerify(() => face.rimPress > 0.9);
            verify(face.rimLift < 0.1);
            compare(rim.visible, true);
            compare(button.mapToItem(root, 0, 0), origin);
            compare(button.width, 180);
            compare(button.height, 72);
            releaseButton();
            compare(clicks.count, 1);
            mouseMove(root, root.width - 1, root.height - 1);
            tryVerify(() => face.rimPress === 0 && face.rimLift === 0);
            compare(rim.visible, false);
            compare(button.mapToItem(root, 0, 0), origin);
        }

        function test_contact_rim_mirrors_mouse_and_keeps_the_fixed_hit_area() {
            theme.applyOptions(theme.normalized({material:"milk", animationsEnabled:true,
                reducedMotion:false, motionStrength:1, motionDistance:12, graphicsQuality:"balanced",
                glossStrength:60, textureStrength:45}));
            settleSettings();
            const face = button.background;
            const side = part(face,"pressContactRim");
            const pull = part(face,"pressPointerPull");
            const origin = button.mapToItem(root,0,0);
            compare(side.visible,false);
            root.mouseHeld = true;
            mousePress(button,12,36);
            tryVerify(() => face.rimPress > 0.9 && side.visible);
            verify(face.rimPose.leftShade > 0 && face.rimPose.rightLight > 0);
            compare(face.rimPose.leftLight,0);
            compare(face.rimPose.rightShade,0);
            verify(side.edgeFraction * side.width <= 6.001);
            mouseMove(button,165,36,20);
            compare(pull.contactPosition.x,12/180);
            verify(face.rimPose.leftShade > 0, "lighting stays anchored through a pull");
            releaseButton(165,36);
            root.mouseHeld = true;
            mousePress(button,168,36);
            tryVerify(() => face.rimPress > 0.9 && face.rimPose.rightShade > 0);
            verify(face.rimPose.leftLight > 0 && face.rimPose.leftShade === 0);
            compare(button.mapToItem(root,0,0),origin);
            compare(button.width,180);
            compare(button.height,72);
            theme.setOption("reduceTransparency",true);
            settleSettings();
            compare(side.visible,false);
            releaseButton(168,36);
            compare(clicks.count,2);
            theme.setOption("reduceTransparency",false);
            settleSettings();
            mouseMove(root,root.width-1,root.height-1);
            tryVerify(() => face.rimPress === 0 && !side.visible);
        }

        function test_canceled_contact_drops_directional_rim() {
            longRelease();
            const face = button.background;
            const pull = part(face, "pressPointerPull");
            const side = part(face, "pressContactRim");
            root.mouseHeld = true;
            mousePress(button, 12, 36);
            tryVerify(() => face.rimPose.leftShade > 0.02 && side.visible);
            verify(pull.holding);
            button.enabled = false;
            tryCompare(pull, "holding", false);
            compare(pull.tracking, false);
            compare(face.rimPress, 0);
            compare(side.visible, false);
            releaseButton(12, 36);
            compare(clicks.count, 0);

            button.enabled = true;
            mouseMove(button, 168, 36);
            tryVerify(() => face.rimLift > 0.01);
            compare(side.visible, false);
            root.mouseHeld = true;
            mousePress(button, 168, 36);
            tryVerify(() => face.rimPose.rightShade > 0.02 && side.visible);
            compare(face.rimPose.leftShade, 0);
            releaseButton(168, 36);
            compare(clicks.count, 1);
        }

        function test_contact_rim_touch_and_keyboard_policy() {
            theme.applyOptions(theme.normalized({material:"milk", animationsEnabled:true,
                reducedMotion:false, motionStrength:1, motionDistance:12, graphicsQuality:"balanced",
                glossStrength:60, textureStrength:45}));
            settleSettings();
            const face = button.background;
            const side = part(face,"pressContactRim");
            root.touchHeld = true;
            touchEvent(button).press(0,button,165,60).commit();
            tryVerify(() => face.rimPress > 0.9 && side.visible);
            verify(face.rimPose.rightShade > 0);
            verify(face.rimPose.topLight > 0, "bottom contact reverses part of the vertical rim");
            theme.setOption("reducedMotion",true);
            settleSettings();
            compare(side.visible,false);
            compare(face.rimPress,0);
            touchEvent(button).release(0,button,165,60).commit();
            root.touchHeld = false;
            theme.setOption("reducedMotion",false);
            settleSettings();
            button.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            tryVerify(() => button.down);
            compare(side.visible,false);
            keyRelease(Qt.Key_Space);
            compare(clicks.count,2);
        }

        function test_ripple_envelope_is_maximal_and_reused_across_phase() {
            const face = button.background;
            const oldWidth = button.width, oldHeight = button.height;
            const pull = part(face, "pressPointerPull");
            const oldContact = pull.contactPosition, oldPhase = face.ripplePhase;
            try {
                button.width = 72;
                button.height = 72;
                button.curve = 36;
                theme.setMotionOption("pressRipple", 1);
                settleSettings();
                pull.contactPosition = Qt.point(0.5, 0.5);
                const p = face.rippleEnvelope;
                fuzzyCompare(p.radius, 34, 0.001);
                const x = p.x, y = p.y;
                face.ripplePhase = 0.2;
                compare(face.rippleEnvelope, p);
                fuzzyCompare(face.ripplePose.x, x, 0.001);
                fuzzyCompare(face.ripplePose.y, y, 0.001);
                face.ripplePhase = 0.75;
                compare(face.rippleEnvelope, p);
                verify(face.ripplePose.radius > 30);
                root.mouseHeld = true;
                mousePress(button, 4, 4);
                tryVerify(() => face.rippleRunning);
                const ring = part(face, "pressRippleRing");
                tryVerify(() => ring.width > 0);
                tryVerify(() => pull.contactPosition.x < 0.25 && pull.contactPosition.y < 0.25);
                const center = face.rippleEnvelope;
                verify(center.x < 36 && center.y < 36);
                // Radius 36: the ring and its two pixel margin fit the disk.
                verify(Math.hypot(center.x-36,center.y-36)+center.radius+2 <= 36.001);
                releaseButton(4,4);
            } finally {
                if (root.mouseHeld) releaseButton(4,4);
                pull.contactPosition = oldContact;
                face.ripplePhase = oldPhase;
                button.width = oldWidth;
                button.height = oldHeight;
                button.curve = Qt.binding(() => theme.radius);
            }
        }
        function test_opt_in_ripple_uses_contact_and_stops_on_accessibility_change() {
            theme.setMotionOption("pressRipple", 1);
            theme.setMotionOption("speed", 0.5);
            settleSettings();
            root.mouseHeld = true;
            mousePress(button, 100, 36);
            const face = button.background;
            const pull = part(face, "pressPointerPull");
            const ring = part(face, "pressRippleRing");
            tryCompare(face, "rippleRunning", true);
            tryVerify(() => pull.contactPosition.x > 0.5, 500);
            tryVerify(() => ring.width > 0, 500, "wait for the first nonzero rendered animation sample");
            theme.setOption("reducedMotion", true);
            settleSettings();
            compare(face.rippleRunning, false);
            compare(ring.visible, false);
            releaseButton(100, 36);
            compare(clicks.count, 1);
        }
        function test_real_press_and_release_use_distinct_curves() {
            theme.applyDessert("jelly");
            theme.setMotionOption("curve", "spring");
            theme.setMotionOption("elasticity", 2);
            theme.setMotionOption("damping", 0);
            theme.setMotionOption("speed", 0.5);
            pressButton();
            fuzzyCompare(button.background.pressure, 1, 0.001, "the press reaches its target on the press schedule");
            releaseButton();
            let rebounded = false;
            for (let elapsed = 0; elapsed < motion.duration("release") + 80; elapsed += 20) {
                wait(20);
                rebounded = rebounded || button.background.pressure < -0.01;
            }
            verify(rebounded, "the real Behavior release overshoots the rest position with the selected spring");
            fuzzyCompare(button.background.pressure, 0, 0.001);
            compare(clicks.count, 1);
        }

        function test_touch_follow_and_depth_are_bounded_without_moving_the_input_plane() {
            theme.applyDessert("mochi");
            theme.setMotionOption("motionDistance", 48);
            theme.setMotionOption("motionStrength", 2);
            theme.setMotionOption("pressDepth", 2);
            theme.setMotionOption("follow", 2);
            theme.setMotionOption("stretch", 2);
            settleSettings();
            const origin = button.mapToItem(root, 0, 0);
            const face = button.background;
            const pull = part(face, "pressPointerPull");
            root.touchHeld = true;
            touchEvent(button).press(0, button, 35, 30).commit();
            wait(motion.duration("press") + 35);
            touchEvent(button).move(0, button, 155, 60).commit();
            wait(25);
            verify(button.down);
            verify(pull.offset.x > 0);
            verify(Math.hypot(pull.offset.x, pull.offset.y) <= 6.001);
            verify(Math.hypot(face.contentOffsetX, face.contentOffset) <= 6.001);
            verify(face.pressDepth <= 6.001);
            compare(button.width, 180);
            compare(button.height, 72);
            compare(button.mapToItem(root, 0, 0), origin);
            verify(face.transform[1].yScale < 1, "only the painted surface squashes");
            touchEvent(button).release(0, button, 155, 60).commit();
            root.touchHeld = false;
            compare(clicks.count, 1);
            theme.setOption("reducedMotion", true);
            settleSettings();
            wait(25);
            compare(face.transform[1].xScale, 1);
            compare(face.transform[1].yScale, 1);
            fuzzyCompare(face.contentOffset, 0, 0.001);
        }

        function test_reduced_motion_while_pressed_preserves_the_click_and_snaps_geometry() {
            longRelease();
            pressButton();
            mouseMove(button, 140, 50, 20);
            wait(20);
            const face = button.background;
            verify(face.contentOffset > 0);
            theme.setOption("reducedMotion", true);
            settleSettings();
            wait(25);
            verify(button.down);
            compare(face.pressDepth, 0);
            compare(face.contentOffsetX, 0);
            compare(face.contentOffset, 0);
            compare(face.transform[1].xScale, 1);
            compare(face.transform[1].yScale, 1);
            releaseButton(140, 50);
            compare(clicks.count, 1);
            wait(150);
            compare(face.pressure, 0);
            mouseClick(button);
            compare(clicks.count, 2);
        }

        function test_disabling_animation_during_release_leaves_no_late_motion() {
            longRelease();
            pressButton();
            releaseButton();
            wait(40);
            verify(button.background.pressure > 0.2);
            theme.setOption("animationsEnabled", false);
            settleSettings();
            wait(20);
            compare(button.background.pressure, 0);
            compare(button.background.contentOffset, 0);
            wait(150);
            compare(button.background.pressure, 0);
            compare(button.background.transform[1].xScale, 1);
            compare(button.background.transform[1].yScale, 1);
        }

        function test_row_capsule_mirrors_and_keeps_its_input_plane() {
            longRelease();
            const knob = part(row, "motionToggleKnob");
            const face = part(row, "motionToggleKnobFace");
            const track = part(row, "motionToggleTrack");
            const old = row.mapToItem(root, 0, 0);
            const before = row.current;
            row.LayoutMirroring.enabled = true;
            tryCompare(row, "mirrored", true);
            tryCompare(knob, "x", before ? 4 : 24, 2000);
            fuzzyCompare(face.width, 24, 0.001);
            fuzzyCompare(face.height, 24, 0.001);
            mouseClick(row);
            tryCompare(knob, "x", before ? 24 : 4, 2000);
            compare(row.current, !before);
            compare(row.mapToItem(root, 0, 0), old);
            verify(face.x + knob.x >= 2);
            verify(face.x + knob.x + face.width <= track.width - 2);
            row.LayoutMirroring.enabled = false;
            tryCompare(row, "mirrored", false);
        }

        function test_segment_contact_keeps_the_painted_capsule_in_bounds() {
            longRelease();
            theme.setMotionOption("follow", 2);
            const indicator = part(segmented, "segmentedIndicator");
            for (const rtl of [false, true]) {
                segmented.LayoutMirroring.childrenInherit = true;
                segmented.LayoutMirroring.enabled = rtl;
                segmented.current = "a";
                tryCompare(segmented, "paintedIndex", 0, 3000);
                const x = rtl ? segmented.width - 80 : 80;
                root.mouseHeld = true;
                mousePress(segmented, x, 24);
                mouseMove(segmented, rtl ? segmented.width - 2 : 2, 2, 50);
                tryVerify(() => Math.abs(segmented.chosenItem.pullOffset.x) > 4,
                    1000, "exercise a real contact beyond the old inset");
                const top = indicator.mapToItem(segmented, 0, 0);
                const bottom = indicator.mapToItem(segmented, indicator.width, indicator.height);
                verify(top.x >= -0.01 && top.y >= -0.01);
                verify(bottom.x <= segmented.width + 0.01 && bottom.y <= segmented.height + 0.01);
                mouseRelease(segmented, rtl ? segmented.width - 2 : 2, 2);
                root.mouseHeld = false;
                compare(segmented.current, "a");
            }
            segmented.LayoutMirroring.enabled = false;
        }

        function test_segment_pose_resizes_and_reverses_without_second_clock() {
            longRelease();
            const indicator = part(segmented, "segmentedIndicator");
            segmented.current = "c";
            tryVerify(() => segmented.paintedIndex > 0.05 && segmented.paintedIndex < 1.95);
            const index = segmented.paintedIndex;
            segmented.width = 300;
            fuzzyCompare(indicator.x, Math.max(0, Math.min(2,index))*100+4, 0.01);
            fuzzyCompare(indicator.pose.scaleX * indicator.pose.scaleY, 1, 0.0001);
            segmented.current = "a";
            fuzzyCompare(segmented.paintedIndex, index, 0.001);
            segmented.visible = false;
            compare(segmented.paintedIndex, 0);
            wait(100);
            compare(segmented.paintedIndex, 0);
            segmented.visible = true;
            theme.setOption("reducedMotion", true);
            settleSettings();
            segmented.current = "c";
            segmented.LayoutMirroring.childrenInherit = true;
            segmented.LayoutMirroring.enabled = true;
            tryCompare(indicator, "mirrored", true);
            fuzzyCompare(indicator.x, 4, 0.01);
            fuzzyCompare(indicator.pose.scaleX, 1, 0.0001);
            segmented.LayoutMirroring.enabled = false;
        }
        function test_selection_animations_finish_on_recipe_and_accessibility_changes() {
            longRelease();
            const knob = part(row, "motionToggleKnob");
            const track = part(row, "motionToggleTrack");
            const selector = part(segmented, "segmentedIndicator");
            mouseClick(row);
            mouseClick(segmented, segmented.width * 5 / 6, segmented.height / 2);
            wait(30);
            verify(row.current);
            compare(segmented.current, "c");
            verify(knob.x < track.width - knob.width - 4);
            verify(selector.x < segmented.slot * 2 + 4);
            theme.applyStyle("fluent");
            settleSettings();
            wait(25);
            fuzzyCompare(knob.x, track.width - knob.width - 4, 0.01);
            fuzzyCompare(selector.x, segmented.slot * 2 + 4, 0.01);
            row.current = false;
            segmented.current = "a";
            wait(20);
            theme.setOption("reducedMotion", true);
            settleSettings();
            wait(25);
            compare(knob.x, 4);
            compare(selector.x, 4);
            wait(120);
            compare(knob.x, 4);
            compare(selector.x, 4);
        }

        function test_level_keeps_direct_drag_and_keyboard_semantics() {
            longRelease();
            const fill = part(level, "levelFill");
            level.level = 80;
            wait(30);
            verify(fill.width < level.background.width * 0.8);
            theme.setOption("reducedMotion", true);
            settleSettings();
            wait(25);
            fuzzyCompare(fill.width, level.background.width * 0.8, 0.01);
            mouseClick(level, 8, level.height / 2);
            compare(level.value, 80, "tapping a label never jumps the level");
            compare(levels.count, 0);
            root.mouseHeld = true;
            mousePress(level, 80, 24);
            mouseMove(level, 160, 24, 20);
            wait(20);
            verify(level.held);
            fuzzyCompare(fill.width, level.background.width, 0.01, "dragging follows the finger without animation lag");
            mouseRelease(level, 160, 24);
            root.mouseHeld = false;
            compare(level.value, 100);
            compare(levels.count, 1);
            level.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Left);
            compare(level.value, 95);
            compare(levels.count, 2);
        }

        function test_keyboard_and_pointer_still_work_with_all_animation_off() {
            theme.setOption("animationsEnabled", false);
            settleSettings();
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(clicks.count, 1);
            compare(button.background.contentOffset, 0);
            row.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(row.current, true);
            mouseClick(segmented, segmented.width / 2, segmented.height / 2);
            compare(segmented.current, "b");
            mouseClick(button);
            compare(clicks.count, 2);
        }

        function test_foam_press_preserves_area_and_input_plane() {
            for (const response of ["classic", "squish"]) {
                theme.setOption("pressResponse", response);
                settleSettings();
                const face = button.background;
                const bounds = button.mapToItem(root, 0, 0);
                const width = button.width;
                const height = button.height;
                pressButton();
                tryVerify(() => face.responseScaleY < 0.999);
                verify(face.responseScaleX > 1);
                verify(face.responseScaleX * face.responseScaleY >= 0.9616 - 0.00001);
                compare(button.width, width);
                compare(button.height, height);
                compare(button.mapToItem(root, 0, 0), bounds);
                releaseButton();
                mouseMove(root, root.width - 1, root.height - 1);
                tryVerify(() => Math.abs(face.responseScaleY - 1) < 0.0001
                    && Math.abs(face.responseScaleX - 1) < 0.0001, motion.duration("release") + 500);
            }
            compare(clicks.count, 2);
            theme.setOption("reducedMotion", true);
            settleSettings();
            pressButton();
            compare(button.background.responseScaleX, 1);
            compare(button.background.responseScaleY, 1);
            releaseButton();
            compare(clicks.count, 3);
        }

        function test_recipe_changes_preserve_materials_and_the_chosen_press_response() {
            theme.applyOptions(theme.normalized({pressResponse: "tilt", material: "jelly",
                surfaceMaterials: {control: "porcelain"}, motionDessert: "mochi"}));
            pressButton();
            const face = button.background;
            verify(Math.abs(face.responseRotation) > 0);
            theme.applyDessert("pudding");
            wait(25);
            compare(theme.pressResponse, "tilt");
            compare(theme.material, "jelly");
            compare(face.finish, "porcelain");
            verify(Math.abs(face.responseRotation) > 0);
            theme.setMotionOption("stretch", 0);
            wait(25);
            compare(face.responseRotation, 0);
            compare(face.responseScaleX, 1);
            compare(face.responseScaleY, 1);
            theme.setOption("reducedMotion", true);
            wait(25);
            compare(face.contentOffsetX, 0);
            compare(face.contentOffset, 0);
            releaseButton();
            compare(clicks.count, 1, "recipe edits keep the original button action");
        }
    }
}
