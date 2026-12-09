// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 640
    height: 500

    QtObject {
        id: ambientTheme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property bool isDark: false
        property bool highContrast: false
        property bool reduceTransparency: false
        property string graphicsQuality: "balanced"
        property int glossStrength: 60
        property int textureStrength: 45
        property bool animationsEnabled: true
        property bool motionEnabled: true
        property bool reducedMotion: false
        property bool fades: true
        property real motionStrength: 1
        property real travel: 12
        property string motionBase: "house"
        property string motionDessert: "marshmallow"
        property var motionOverrides: ({})
        property int radius: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? ms : 0; }
    }
    QtObject {
        id: timerModel
        property bool running: false
        property bool paused: false
        property bool finished: false
        property bool focus: false
        property int remaining: 300
        function add(minutes) { remaining += minutes * 60; }
        function togglePause() { paused = !paused; running = !paused; }
        function cancel() { running = false; paused = false; remaining = 0; }
    }
    QtObject {
        id: mediaModel
        property bool playing: false
        property bool paused: false
        readonly property bool present: playing || paused
        property string title: "재생 중인 음악"
        property string artist: "연주자"
        function previous() {}
        function next() {}
        function toggle() { playing = !playing; paused = !playing; }
    }
    Component {
        id: mascotComponent
        Shell.Mascot { x: 24; y: 24; theme: ambientTheme }
    }
    Component {
        id: islandComponent
        Shell.Island { x: 100; y: 100; theme: ambientTheme; timer: timerModel; media: mediaModel }
    }
    Component {
        id: nativeHostComponent
        Window {
            id: nativeHost
            width: 420
            height: 350
            visible: false
            property alias island: nativeIsland
            property alias mascot: nativeMascot
            Shell.Island {
                id: nativeIsland
                x: 24
                y: 100
                theme: ambientTheme
                timer: timerModel
                media: mediaModel
                // ScreenShell supplies the QsWindow request in this same way.
                presentationActive: nativeHost.visible
            }
            Shell.Mascot {
                id: nativeMascot
                x: 24
                y: 24
                theme: ambientTheme
                mood: "sleep"
                // No owner override: verify Qt's attached native Window state too.
            }
        }
    }
    TestCase {
        name: "AmbientMotion"
        when: windowShown

        function init() {
            ambientTheme.highContrast = false;
            ambientTheme.reduceTransparency = false;
            ambientTheme.graphicsQuality = "balanced";
            ambientTheme.glossStrength = 60;
            ambientTheme.textureStrength = 45;
            ambientTheme.animationsEnabled = true;
            ambientTheme.motionEnabled = true;
            ambientTheme.reducedMotion = false;
            ambientTheme.fades = true;
            ambientTheme.motionBase = "house";
            ambientTheme.motionDessert = "marshmallow";
            ambientTheme.motionOverrides = ({});
            ambientTheme.travel = 12;
            timerModel.running = false;
            timerModel.paused = false;
            timerModel.finished = false;
            timerModel.remaining = 300;
            mediaModel.playing = false;
            mediaModel.paused = false;
        }
        function make(component, properties) {
            const item = createTemporaryObject(component, root, properties || {});
            verify(item !== null);
            waitForRendering(item);
            return item;
        }
        function test_mascot_expressions_are_distinct_even_without_motion() {
            ambientTheme.reducedMotion = true;
            const mascot = make(mascotComponent);
            const eye = findChild(mascot, "mascotLeftEye");
            const mouth = findChild(mascot, "mascotMouth");
            const shine = findChild(mascot, "mascotLeftCatchlight");
            const smile = findChild(mascot, "mascotSmileHighlight");
            compare(eye.height, 7);
            compare(mouth.width, 7);
            compare(shine.visible, true);
            mascot.mood = "sleep";
            compare(eye.height, 2);
            compare(mouth.width, 4);
            compare(shine.visible, false);
            mascot.mood = "happy";
            compare(eye.height, 8);
            compare(mouth.width, 12);
            compare(smile.visible, true);
            compare(mascot.celebrating, false);
            compare(findChild(mascot, "mascotBlink").running, false);
            compare(findChild(mascot, "mascotBreathing").running, false);
        }
        function test_curious_and_relieved_moods_are_static_and_distinct() {
            ambientTheme.reducedMotion = true;
            const mascot = make(mascotComponent);
            const left = findChild(mascot, "mascotLeftEye");
            const right = findChild(mascot, "mascotRightEye");
            const brow = findChild(mascot, "mascotRightBrow");
            const mouth = findChild(mascot, "mascotMouth");
            mascot.mood = "curious";
            compare(left.height, 5);
            compare(right.height, 8);
            verify(brow.visible);
            compare(mouth.width, 6);
            verify(!mascot.celebrating);
            ambientTheme.highContrast = true;
            verify(brow.visible);
            mascot.mood = "relieved";
            compare(left.height, 2);
            compare(right.height, 2);
            compare(mouth.width, 10);
            verify(!brow.visible);
            verify(!findChild(mascot, "mascotLeftCatchlight").visible);
            ambientTheme.reducedMotion = false;
            compare(findChild(mascot, "mascotBlink").running, false);
            compare(findChild(mascot, "mascotBreathing").running, false);
            verify(!mascot.celebrating);
            mascot.presentationActive = false;
            mascot.mood = "curious";
            verify(!mascot.celebrating);
            compare(findChild(mascot, "mascotBlink").running, false);
            compare(mascot.cheerPhase, 0);
        }
        function test_mascot_touch_has_fixed_hit_plane_and_preserves_mood() {
            const passive = make(mascotComponent, {x: 300});
            compare(findChild(passive, "mascotTouchTarget"), null);
            const mascot = make(mascotComponent, {interactive: true, width: 76, height: 60});
            const target = findChild(mascot, "mascotTouchTarget");
            verify(target !== null && target.visible && target.enabled);
            const before = target.mapToItem(root, 0, 0);
            mousePress(target, 38, 30, Qt.LeftButton);
            verify(mascot.touchOwned);
            tryVerify(() => mascot.contactPhase > 0.95);
            verify(mascot.bodyScaleY < 0.91 && mascot.bodyScaleX > 1.09);
            compare(mascot.mood, "calm");
            compare(target.width, 76);
            compare(target.height, 60);
            compare(target.mapToItem(root, 0, 0), before);
            mouseRelease(target, 38, 30, Qt.LeftButton);
            tryVerify(() => !mascot.touching);
            compare(mascot.contactPhase, 0);
            compare(mascot.bodyScaleY, 1);
            compare(mascot.mood, "calm");
            mascot.width = 47;
            compare(target.enabled, false);
        }
        function test_mascot_short_click_and_keyboard_have_finite_feedback() {
            const mascot = make(mascotComponent, {interactive: true, width: 76, height: 60});
            const target = findChild(mascot, "mascotTouchTarget");
            mouseClick(target, 38, 30, Qt.LeftButton);
            tryVerify(() => mascot.contactPhase > 0.5);
            tryVerify(() => !mascot.touching);
            target.forceActiveFocus();
            keyClick(Qt.Key_Return);
            tryVerify(() => mascot.contactPhase > 0.5);
            tryVerify(() => !mascot.touching);
            keyPress(Qt.Key_Space);
            tryVerify(() => mascot.contactPhase > 0.95);
            keyRelease(Qt.Key_Space);
            tryVerify(() => !mascot.touching);
            compare(mascot.contactPhase, 0);
        }
        function test_mascot_repeated_contact_and_policy_retire_previous_intent() {
            const mascot = make(mascotComponent, {interactive: true, width: 76, height: 60});
            const target = findChild(mascot, "mascotTouchTarget");
            mousePress(target, 38, 30, Qt.LeftButton);
            tryVerify(() => mascot.contactPhase > 0.95);
            mouseRelease(target, 38, 30, Qt.LeftButton);
            wait(30);
            const before = mascot.contactPhase;
            mousePress(target, 38, 30, Qt.LeftButton);
            fuzzyCompare(mascot.contactPhase, before, 0.12);
            tryVerify(() => mascot.contactPhase > 0.95);
            ambientTheme.reducedMotion = true;
            compare(mascot.touching, false);
            compare(mascot.contactPhase, 0);
            compare(mascot.bodyScaleY, 1);
            ambientTheme.reducedMotion = false;
            mouseRelease(target, 38, 30, Qt.LeftButton);
            wait(100);
            compare(mascot.contactPhase, 0);
            mousePress(target, 38, 30, Qt.LeftButton);
            tryVerify(() => mascot.contactPhase > 0.5);
            mascot.presentationActive = false;
            compare(mascot.touching, false);
            compare(mascot.contactPhase, 0);
            compare(target.enabled, false);
            mascot.presentationActive = true;
            mouseRelease(target, 38, 30, Qt.LeftButton);
            wait(100);
            compare(mascot.contactPhase, 0);
            compare(mascot.touching, false);
        }
        function test_mascot_real_touch_and_static_reduced_motion_feedback() {
            ambientTheme.reducedMotion = true;
            const mascot = make(mascotComponent, {interactive: true, width: 76, height: 60});
            const target = findChild(mascot, "mascotTouchTarget");
            const finger = touchEvent(target);
            finger.press(0, target, 38, 30).commit();
            try {
                tryVerify(() => mascot.touchDown);
                compare(mascot.contactPhase, 0);
                compare(mascot.bodyScaleY, 1);
                compare(findChild(mascot, "mascotLeftEye").height, 2);
                compare(mascot.mood, "calm");
            } finally {
                finger.release(0, target, 38, 30).commit();
            }
            tryVerify(() => !mascot.touchDown && !mascot.touching);
            compare(findChild(mascot, "mascotLeftEye").height, 7);
            ambientTheme.reducedMotion = false;
            finger.press(0, target, 38, 30).commit();
            try {
                tryVerify(() => mascot.contactPhase > 0.9);
                compare(findChild(mascot, "mascotBlink").running, false);
            } finally {
                finger.release(0, target, 38, 30).commit();
            }
            tryVerify(() => !mascot.touching);
            compare(mascot.contactPhase, 0);
        }
        function test_mascot_contact_cancels_when_dragged_outside() {
            const mascot = make(mascotComponent, {interactive: true, width: 76, height: 60});
            const target = findChild(mascot, "mascotTouchTarget");
            mousePress(target, 38, 30, Qt.LeftButton);
            try {
                tryVerify(() => mascot.contactPhase > 0.9);
                mouseMove(target, target.width + 40, 30);
            } finally {
                mouseRelease(target, target.width + 40, 30, Qt.LeftButton);
            }
            tryVerify(() => !mascot.touching);
            compare(mascot.contactPhase, 0);
            compare(mascot.tapEligible, false);
            compare(mascot.mood, "calm");
        }
        function test_sleep_contact_retires_breath_and_resumes_without_celebration() {
            const mascot = make(mascotComponent, {interactive: true, width: 76, height: 60, mood: "sleep"});
            const target = findChild(mascot, "mascotTouchTarget");
            const breathing = findChild(mascot, "mascotBreathing");
            tryVerify(() => mascot.breathPhase > 0.3, 3000);
            const painted = mascot.breathPhase;
            mousePress(target, 38, 30, Qt.LeftButton);
            try {
                compare(breathing.running, false);
                fuzzyCompare(mascot.breathPhase, painted, 0.12);
                tryVerify(() => mascot.contactPhase > 0.95);
                compare(mascot.breathPhase, 0);
                compare(mascot.celebrating, false);
            } finally {
                mouseRelease(target, 38, 30, Qt.LeftButton);
            }
            tryCompare(breathing, "running", true);
            compare(mascot.contactPhase, 0);
            compare(mascot.mood, "sleep");
        }
        function test_mascot_landing_has_grounded_compression_and_finish_fallback() {
            const mascot = make(mascotComponent);
            const halo = findChild(mascot, "mascotContactPenumbra");
            const sheen = findChild(mascot, "mascotCrownSheen");
            verify(halo.visible && sheen.visible);
            mascot.cheer();
            tryVerify(() => mascot.lift > 1);
            tryVerify(() => mascot.cheerPhase < -0.03 && mascot.lift === 0);
            tryVerify(() => !mascot.celebrating);
            compare(mascot.cheerPhase, 0);
            ambientTheme.graphicsQuality = "simple";
            verify(!halo.visible && !sheen.visible);
            ambientTheme.graphicsQuality = "balanced";
            ambientTheme.reduceTransparency = true;
            verify(!halo.visible && !sheen.visible);
            ambientTheme.reduceTransparency = false;
            ambientTheme.highContrast = true;
            verify(!halo.visible && !sheen.visible);
        }
        function test_mascot_contact_shadow_stays_on_the_ground() {
            const mascot = make(mascotComponent);
            const shadow = findChild(mascot, "mascotContactShadow");
            const artwork = findChild(mascot, "mascotArtwork");
            const figure = findChild(mascot, "mascotFigure");
            const ground = shadow.mapToItem(root, shadow.width / 2, shadow.height);
            compare(shadow.parent, artwork);
            compare(figure.parent, artwork);
            mascot.cheer();
            tryVerify(() => mascot.lift > 1, 2000);
            fuzzyCompare(shadow.mapToItem(root, shadow.width / 2, shadow.height).y, ground.y, 0.001);
            verify(shadow.opacity < 0.55);
            verify(shadow.width > 68, "the airborne shadow diffuses outward");
            tryCompare(mascot, "celebrating", false, 3000);
            compare(mascot.lift, 0);
            fuzzyCompare(shadow.opacity, 0.55, 0.001);
            fuzzyCompare(shadow.width, 68, 0.001);
            mascot.cheer();
            mascot.presentationActive = false;
            compare(mascot.celebrating, false);
            compare(mascot.lift, 0);
            compare(mascot.cheerPhase, 0);
        }
        function test_mascot_contour_yields_with_real_contact_and_settles() {
            const mascot = make(mascotComponent, {interactive: true, width: 76, height: 60});
            const target = findChild(mascot, "mascotTouchTarget");
            const body = findChild(mascot, "mascotBody");
            const eye = findChild(mascot, "mascotLeftEye");
            const cheek = findChild(mascot, "mascotLeftCheek");
            const mouth = findChild(mascot, "mascotMouth");
            const sheen = findChild(mascot, "mascotCrownSheen");
            verify(target && body && eye && cheek && mouth && sheen);
            const top = body.topLeftRadius;
            const base = body.bottomLeftRadius;
            const eyeX = eye.parent.x;
            const mouthY = mouth.y;
            const cheekWidth = cheek.width;
            const sheenWidth = sheen.width;
            const ground = target.mapToItem(root, 0, 0);
            mousePress(target, 38, 30, Qt.LeftButton);
            try {
                tryVerify(() => mascot.contactPhase > 0.95);
                verify(body.topLeftRadius < top && body.bottomLeftRadius < base);
                compare(body.topRightRadius, body.topLeftRadius);
                compare(body.bottomRightRadius, body.bottomLeftRadius);
                verify(eye.parent.x < eyeX && mouth.y > mouthY);
                verify(cheek.width > cheekWidth && sheen.width > sheenWidth);
                compare(target.mapToItem(root, 0, 0), ground);
                compare(mascot.mood, "calm");
            } finally {
                mouseRelease(target, 38, 30, Qt.LeftButton);
            }
            tryVerify(() => !mascot.touching);
            fuzzyCompare(body.topLeftRadius, top, 0.001);
            fuzzyCompare(body.bottomLeftRadius, base, 0.001);
            fuzzyCompare(eye.parent.x, eyeX, 0.001);
            fuzzyCompare(mouth.y, mouthY, 0.001);
            fuzzyCompare(cheek.width, cheekWidth, 0.001);
            fuzzyCompare(sheen.width, sheenWidth, 0.001);
            mascot.cheerPhase = -1;
            verify(body.topLeftRadius < top);
            mascot.cheerPhase = 1;
            fuzzyCompare(body.topLeftRadius, top, 0.001);
            mascot.cheerPhase = -1;
            ambientTheme.highContrast = true;
            verify(!sheen.visible);
            ambientTheme.reducedMotion = true;
            compare(mascot.bodyScaleY, 1);
            fuzzyCompare(body.topLeftRadius, top, 0.001);
            fuzzyCompare(eye.parent.x, eyeX, 0.001);
            ambientTheme.reducedMotion = false;
            mascot.cheerPhase = -1;
            mascot.presentationActive = false;
            fuzzyCompare(body.topLeftRadius, top, 0.001);
        }
        function test_mascot_density_follows_painted_compression_not_time() {
            const mascot=make(mascotComponent);
            const stop=findChild(mascot,"mascotDensityStop");
            const base=findChild(mascot,"mascotDensityBase");
            verify(stop && base);
            const neutral=String(base.color);
            fuzzyCompare(stop.position,0.76,0.001);
            mascot.cheerPhase=-1;
            verify(mascot.bodyScaleY<1);
            verify(stop.position<0.76);
            verify(String(base.color)!==neutral);
            mascot.cheerPhase=1;
            fuzzyCompare(stop.position,0.76,0.001);
            compare(String(base.color),neutral);
            ambientTheme.textureStrength=0;
            mascot.cheerPhase=-1;
            fuzzyCompare(stop.position,0.76,0.001);
            ambientTheme.reducedMotion=true;
            compare(mascot.bodyScaleY,1);
        }
        function test_mascot_density_composes_with_contact_and_landing_light() {
            const mascot = make(mascotComponent);
            const stop = findChild(mascot, "mascotDensityStop");
            const base = findChild(mascot, "mascotDensityBase");
            const halo = findChild(mascot, "mascotContactPenumbra");
            const sheen = findChild(mascot, "mascotCrownSheen");
            verify(stop && base && halo && sheen);
            const neutral = String(base.color);
            const restingSheen = sheen.opacity;
            mascot.contactPhase = 1;
            verify(mascot.bodyScaleY < 1);
            verify(stop.position < 0.76 && String(base.color) !== neutral);
            verify(halo.visible && sheen.visible);
            verify(sheen.opacity < restingSheen);
            mascot.contactPhase = -0.25;
            verify(mascot.bodyScaleY > 1);
            fuzzyCompare(stop.position, 0.76, 0.001);
            compare(String(base.color), neutral);
            mascot.contactPhase = 0;
            mascot.cheerPhase = mascot.landingPhase;
            verify(mascot.bodyScaleY < 1);
            compare(mascot.lift, 0);
            verify(stop.position < 0.76 && String(base.color) !== neutral);
            ambientTheme.reducedMotion = true;
            compare(mascot.bodyScaleY, 1);
            fuzzyCompare(stop.position, 0.76, 0.001);
            compare(String(base.color), neutral);
        }
        function test_mascot_scales_and_obeys_finish_preferences() {
            ambientTheme.reducedMotion = true;
            const mascot = make(mascotComponent, {width: 38, height: 30});
            const art = findChild(mascot, "mascotArtwork");
            const body = findChild(mascot, "mascotBody");
            const eye = findChild(mascot, "mascotLeftEye");
            compare(art.scale, 0.5);
            compare(art.mapToItem(mascot, 38, 60).y, 30);
            verify(body.gradient !== null);
            ambientTheme.graphicsQuality = "simple";
            compare(mascot.richFinish, false);
            compare(body.gradient, null);
            ambientTheme.graphicsQuality = "balanced";
            ambientTheme.glossStrength = 0;
            ambientTheme.textureStrength = 0;
            compare(body.gradient, null);
            ambientTheme.glossStrength = 60;
            ambientTheme.textureStrength = 45;
            verify(body.gradient !== null);
            ambientTheme.highContrast = true;
            compare(body.gradient, null);
            compare(body.border.width, 2);
            compare(body.border.color, mascot.ink);
            compare(eye.color, mascot.ink);
            compare(findChild(mascot, "mascotContactShadow").visible, false);
            mascot.width = 152;
            mascot.height = 120;
            compare(art.scale, 2);
            compare(art.mapToItem(mascot, 38, 60).y, 120);
        }
        function test_foam_celebration_and_opaque_finish() {
            const mascot = make(mascotComponent);
            mascot.cheer();
            tryVerify(() => mascot.lift > 1, 2000);
            fuzzyCompare(mascot.bodyScaleX * mascot.bodyScaleY, 1, 0.001);
            ambientTheme.reduceTransparency = true;
            compare(mascot.richFinish, false);
            compare(findChild(mascot, "mascotContactShadow").visible, false);
            compare(findChild(mascot, "mascotBody").gradient, null);
            ambientTheme.reduceTransparency = false;
            compare(mascot.richFinish, true);
            mascot.presentationActive = false;
            compare(mascot.bodyScaleX, 1);
            compare(mascot.bodyScaleY, 1);
            compare(mascot.lift, 0);
        }
        function test_sleep_to_happy_preserves_the_painted_breath_then_compresses() {
            const mascot = make(mascotComponent, {mood: "sleep"});
            tryVerify(() => mascot.breathPhase > 0.4, 3000);
            const old = mascot.breathPhase;
            mascot.mood = "happy";
            verify(mascot.celebrating);
            fuzzyCompare(mascot.breathPhase, old, 0.01);
            tryVerify(() => mascot.cheerPhase < -0.1);
            tryCompare(mascot, "celebrating", false, 3000);
            compare(mascot.breathPhase, 0);
            compare(mascot.bodyScaleX, 1);
            compare(mascot.bodyScaleY, 1);
            ambientTheme.motionOverrides = ({stretch: 0});
            mascot.cheer();
            tryVerify(() => mascot.cheerPhase < -0.1);
            compare(mascot.bodyScaleX, 1);
            compare(mascot.bodyScaleY, 1);
            mascot.presentationActive = false;
            compare(mascot.celebrating, false);
        }
        function test_recipe_change_stops_a_celebration_at_rest() {
            const mascot = make(mascotComponent);
            mascot.cheer();
            verify(mascot.celebrating);
            wait(60);
            verify(mascot.cheerPhase !== 0);
            ambientTheme.motionDessert = "jelly";
            compare(mascot.celebrating, false);
            compare(mascot.cheerPhase, 0);
            compare(mascot.bodyScaleX, 1);
            compare(mascot.bodyScaleY, 1);
            wait(500);
            compare(mascot.cheerPhase, 0, "stopped groups cannot resume an old hop");
        }
        function test_sleep_breathing_stops_for_ambient_off_hidden_and_reduced_motion() {
            const mascot = make(mascotComponent, {mood: "sleep"});
            const breathing = findChild(mascot, "mascotBreathing");
            tryVerify(() => mascot.breathPhase > 0);
            ambientTheme.motionOverrides = ({ambientEnabled: false});
            compare(breathing.running, false);
            compare(mascot.breathPhase, 0);
            compare(mascot.bodyScaleY, 1);
            ambientTheme.motionOverrides = ({});
            tryCompare(breathing, "running", true);
            mascot.visible = false;
            compare(breathing.running, false);
            compare(mascot.breathPhase, 0);
            mascot.visible = true;
            tryCompare(breathing, "running", true);
            ambientTheme.reducedMotion = true;
            compare(breathing.running, false);
            compare(mascot.breathPhase, 0);
            wait(100);
            compare(mascot.bodyScaleY, 1);
        }
        function test_sleep_breathing_keeps_the_mascot_body_area() {
            const mascot = make(mascotComponent, {mood: "sleep"});
            tryVerify(() => mascot.breathPhase > 0.5);
            verify(mascot.bodyScaleY > 1);
            verify(mascot.bodyScaleX < 1);
            fuzzyCompare(mascot.bodyScaleX * mascot.bodyScaleY, 1, 0.001);
        }
        function test_ambient_off_also_stops_blink_timer() {
            const mascot = make(mascotComponent);
            const blink = findChild(mascot, "mascotBlink");
            compare(blink.running, true);
            ambientTheme.motionOverrides = ({ambientEnabled: false});
            compare(blink.running, false);
            compare(mascot.blinking, false);
        }
        function test_equalizer_returns_to_static_bars_when_ambient_is_disabled() {
            mediaModel.playing = true;
            const island = make(islandComponent);
            const process = findChild(island, "islandSpectrum");
            const bar = findChild(island, "islandMediaBar-0");
            for (const setting of ["ambient", "animations", "visible"]) {
                tryCompare(process, "running", true);
                process.stdout.read('{"bars":[1,0,0,0,0,0]}');
                tryVerify(() => bar.height > 3);
                if (setting === "ambient") ambientTheme.motionOverrides = {ambientEnabled: false};
                if (setting === "animations") ambientTheme.animationsEnabled = false;
                if (setting === "visible") island.visible = false;
                compare(process.running, false);
                tryCompare(bar, "height", 3);
                ambientTheme.motionOverrides = {};
                ambientTheme.animationsEnabled = true;
                island.visible = true;
            }
        }
        function test_reduced_motion_settles_an_opening_island() {
            timerModel.running = true;
            const island = make(islandComponent);
            island.expanded = true;
            tryCompare(island, "morphing", true);
            ambientTheme.reducedMotion = true;
            compare(island.morphing, false);
            compare(island.displayWidth, island.targetWidth);
            compare(island.displayHeight, island.targetHeight);
            compare(island.displayScale, 1);
            compare(island.displayX, 0);
            compare(island.displayY, 0);
            wait(400);
            compare(island.displayWidth, island.targetWidth);
            compare(island.expanded, true);
        }
        function test_faded_island_contents_reach_their_target() {
            // Each fade starts from a change handler; its target must already
            // follow that change or the opened island stays blank.
            timerModel.running = true;
            const island = make(islandComponent);
            tryCompare(island, "displayOpacity", 1, 1000);
            island.expanded = true;
            tryCompare(island, "contentMix", 1, 1000);
            island.expanded = false;
            tryCompare(island, "contentMix", 0, 1000);
            island.level = 40;
            tryCompare(island, "displayLevel", 40, 1000);
            island.level = 70;
            tryCompare(island, "displayLevel", 70, 1000);
            island.level = -1;
            timerModel.running = false;
            tryCompare(island, "displayOpacity", 0, 1000);
        }
        function test_ambient_off_keeps_functional_island_morphing() {
            ambientTheme.motionOverrides = ({ambientEnabled: false});
            timerModel.running = true;
            const island = make(islandComponent);
            const closedWidth = island.targetWidth;
            island.expanded = true;
            tryCompare(island, "morphing", true);
            tryCompare(island, "displayWidth", island.targetWidth, 1000);
            verify(island.displayWidth > closedWidth);
        }
        function test_disabling_motion_during_exit_keeps_the_island_hidden() {
            timerModel.running = true;
            const island = make(islandComponent);
            tryCompare(island, "displayOpacity", 1);
            timerModel.cancel();
            ambientTheme.motionEnabled = false;
            compare(island.displayOpacity, 0);
            compare(island.expanded, false);
            wait(400);
            compare(island.displayOpacity, 0, "old fade and geometry groups remain stopped");
        }
        function test_native_window_hide_stops_ambient_work_and_reopens_collapsed_data() {
            return [{tag: "folded spectrum", open: false}, {tag: "expanded controls", open: true}];
        }
        function test_native_window_hide_stops_ambient_work_and_reopens_collapsed(data) {
            mediaModel.playing = true;
            const host = createTemporaryObject(nativeHostComponent, root);
            verify(host !== null);
            host.visible = true;
            tryCompare(host.island, "presentationVisible", true);
            waitForRendering(host.island);
            const breathing = findChild(host.mascot, "mascotBreathing");
            const bar = findChild(host.island, "islandMediaBar-0");
            verify(bar !== null);
            const process = findChild(host.island, "islandSpectrum");
            tryCompare(process, "running", true);
            process.stdout.read('{"bars":[1,0,0,0,0,0]}');
            tryVerify(() => host.mascot.breathPhase > 0 && bar.height > 3);
            host.island.expanded = data.open;
            compare(process.running, !data.open);
            host.visible = false;
            compare(host.mascot.visible, true, "hiding a native window does not hide its Items");
            compare(host.island.visible, true);
            compare(host.mascot.presentationVisible, false);
            compare(host.island.presentationVisible, false);
            compare(host.island.expanded, false);
            compare(host.island.keyboardFocused, false);
            compare(breathing.running, false);
            compare(host.mascot.breathPhase, 0);
            compare(process.running, false);
            tryCompare(bar, "height", 3);
            wait(150);
            compare(host.mascot.breathPhase, 0);
            tryCompare(bar, "height", 3);
            host.visible = true;
            tryCompare(host.island, "presentationVisible", true);
            compare(host.island.expanded, false, "an old open panel is not restored after fullscreen");
            tryCompare(breathing, "running", true);
            tryCompare(process, "running", true);
        }
        function test_native_hide_cancels_a_queued_keyboard_focus_request() {
            timerModel.running = true;
            const host = createTemporaryObject(nativeHostComponent, root);
            verify(host !== null);
            host.visible = true;
            tryCompare(host.island, "presentationVisible", true);
            host.island.expanded = true;
            host.visible = false;
            wait(100);
            compare(host.visible, false);
            compare(host.island.expanded, false);
            compare(host.island.keyboardFocused, false);
            compare(host.island.body.activeFocus, false);
        }
        function test_native_hide_cancels_a_held_control_without_invoking_it() {
            timerModel.running = true;
            const host = createTemporaryObject(nativeHostComponent, root, {height: 640});
            verify(host !== null);
            host.visible = true;
            tryCompare(host.island, "presentationVisible", true);
            host.island.expanded = true;
            tryCompare(host.island, "morphing", false, 3000);
            tryCompare(host.island, "displayWidth", host.island.targetWidth, 1000);
            tryCompare(host.island, "displayHeight", host.island.targetHeight, 1000);
            tryCompare(host.island, "contentMix", 1, 1000);
            const more = findChild(host.island, "islandAddMinute");
            verify(more !== null && more.visible && more.enabled);
            const scroll = findChild(host.island, "islandScroll");
            verify(scroll !== null);
            host.island.revealControl(more);
            tryVerify(() => {
                const center = more.mapToItem(scroll, more.width / 2, more.height / 2);
                const windowCenter = more.mapToItem(host.contentItem, more.width / 2, more.height / 2);
                return more.width >= 48 && more.height >= 48
                    && center.x >= 0 && center.x < scroll.width && center.y >= 0 && center.y < scroll.height
                    && windowCenter.x >= 0 && windowCenter.x < host.width
                    && windowCenter.y >= 0 && windowCenter.y < host.height;
            });
            verify(waitForRendering(more));
            const finger = touchEvent(more);
            finger.press(0, more, more.width / 2, more.height / 2).commit();
            try {
                tryVerify(() => more.background.pressure > 0);
                host.visible = false;
                compare(more.enabled, false);
                compare(more.background.pressure, 0);
            } finally {
                finger.release(0, more, more.width / 2, more.height / 2).commit();
            }
            host.visible = true;
            tryCompare(host.island, "presentationVisible", true);
            compare(timerModel.remaining, 300, "a release after a native hide cannot add a minute");
            compare(host.island.expanded, false);
        }
        function test_activity_changes_in_a_hidden_window_remain_static() {
            const host = createTemporaryObject(nativeHostComponent, root);
            verify(host !== null);
            compare(host.visible, false);
            mediaModel.playing = true;
            host.island.level = 80;
            host.island.expanded = true;
            host.mascot.mood = "happy";
            host.mascot.cheer();
            wait(100);
            compare(host.island.presentationVisible, false);
            compare(host.island.expanded, false);
            compare(host.island.morphing, false);
            compare(host.island.displayLevel, 80);
            compare(host.island.displayWidth, host.island.targetWidth);
            compare(host.mascot.celebrating, false);
            compare(host.mascot.cheerPhase, 0);
            compare(findChild(host.mascot, "mascotBlink").running, false);
        }
        function test_island_dark_controls_keep_contrast_and_settle_a_held_press() {
            timerModel.running = true;
            const island = make(islandComponent);
            island.expanded = true;
            tryCompare(island, "displayWidth", island.targetWidth, 1000);
            const more = findChild(island, "islandAddMinute");
            verify(more.background.color.a < 0.5, "the dark island keeps its translucent button surface");
            ambientTheme.motionDessert = "jelly";
            verify(more.background.color.a < 0.5, "a recipe switch cannot replace the island palette");
            mousePress(more);
            try {
                tryVerify(() => more.background.pressure > 0);
                ambientTheme.reducedMotion = true;
                compare(more.background.pressure, 0);
                compare(more.background.contentOffset, 0);
                wait(150);
                compare(more.background.pressure, 0);
            } finally { mouseRelease(more); }
        }
        function test_large_island_bounds_the_strongest_spring_recipe() {
            ambientTheme.motionDessert = "jelly";
            ambientTheme.motionOverrides = ({curve: "spring", elasticity: 2, damping: 0, stretch: 2});
            timerModel.running = true;
            const island = make(islandComponent);
            const closedWidth = island.targetWidth;
            const closedHeight = island.targetHeight;
            island.expanded = true;
            const maximumWidth = Math.max(closedWidth, island.targetWidth) * 1.12;
            const maximumHeight = Math.max(closedHeight, island.targetHeight) * 1.12;
            for (let frame = 0; frame < 18; ++frame) {
                wait(30);
                verify(island.body.width <= maximumWidth + 1);
                verify(island.body.height <= maximumHeight + 1);
                verify(island.body.scale <= 1.035);
            }
        }
        function test_island_keyboard_controls_keep_large_touch_targets() {
            ambientTheme.motionEnabled = false;
            timerModel.running = true;
            const island = make(islandComponent);
            verify(island.body.height >= 48);
            findChild(island, "islandExpand").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(island.expanded, true);
            waitForRendering(island);
            const more = findChild(island, "islandAddMinute");
            const cancel = findChild(island, "islandTimerCancel");
            verify(more.width >= 48 && more.height >= 48);
            verify(cancel.width >= 48 && cancel.height >= 48);
            mouseClick(more);
            compare(timerModel.remaining, 360);
            mouseClick(cancel);
            compare(island.active, false);
        }
        function test_motion_changes_keep_pinned_paused_activities_and_feedback() {
            timerModel.running = true;
            mediaModel.playing = true;
            const island = make(islandComponent);
            island.expand();
            tryCompare(island, "displayWidth", island.targetWidth, 1000);
            island.pinned = true;
            timerModel.togglePause();
            mediaModel.toggle();
            island.level = 70;
            island.notice = "충전 중";
            ambientTheme.motionDessert = "pudding";
            wait(25);
            compare(island.expanded, true);
            compare(island.pinned, true);
            compare(island.hasTimer, true, "a paused timer survives motion changes");
            compare(island.hasMedia, true, "a paused player remains available");
            compare(island.activityCount, 2);
            compare(island.primaryKind, "volume");
            const bar = findChild(island, "islandMediaBar-0");
            compare(findChild(island, "islandSpectrum").running, false);
            tryCompare(bar, "height", 3);
            ambientTheme.reducedMotion = true;
            compare(island.expanded, true);
            compare(island.pinned, true);
            compare(island.morphing, false);
            compare(island.displayWidth, island.targetWidth);
            island.collapse();
            compare(island.hasTimer, true);
            compare(island.hasMedia, true);
        }
    }
}
