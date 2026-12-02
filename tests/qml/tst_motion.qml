// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell
import "shell/motion.js" as Motion

Item {
    id: root
    width: 480
    height: 640

    Component { id: configFactory; Shell.Config {} }
    Component { id: styleFactory; Shell.MotionStyle {} }
    Component {
        id: animationFactory
        Item {
            id: probe
            required property var theme
            property real progress: 0
            readonly property bool running: animation.running
            readonly property int actualEasing: animation.easing.type
            function play() { animation.stop(); progress = 0; animation.restart(); }
            Shell.MotionStyle { id: curve; theme: probe.theme; channel: "controls" }
            NumberAnimation {
                id: animation
                target: probe
                property: "progress"
                from: 0
                to: 1
                duration: 180
                easing.type: curve.easing("release")
                easing.bezierCurve: curve.bezierCurve("release")
                easing.overshoot: curve.overshoot
            }
        }
    }
    QtObject {
        id: legacyTheme
        property bool motionEnabled: true
        property bool fades: true
        property real travel: 12
        property real motionStrength: 1
        function duration(ms) { return motionEnabled ? Math.min(60, ms) : 0; }
    }

    TestCase {
        name: "MotionRecipes"
        when: windowShown

        function init() {
            TestFileStore.reset();
            legacyTheme.motionEnabled = true;
            legacyTheme.fades = true;
            legacyTheme.travel = 12;
        }

        function config(data) {
            if (data !== undefined)
                TestFileStore.files = {"/test-config/marshmallow-touch.json": typeof data === "string" ? data : JSON.stringify(data)};
            const item = createTemporaryObject(configFactory, root);
            verify(item !== null);
            return item;
        }

        function style(theme, channel) {
            const item = createTemporaryObject(styleFactory, root, {theme: theme, channel: channel || "controls"});
            verify(item !== null);
            return item;
        }

        function test_legacy_file_migrates_without_changing_accessibility() {
            const theme = config({animationScale: 0.5, motionStrength: 1.4, motionDistance: 24,
                                  reducedMotion: true, fades: false, flavour: "Mint", memo: "keep"});
            compare(theme.speed, 2);
            compare(theme.motionStrength, 1.4);
            compare(theme.motionDistance, 24);
            compare(theme.motionBase, "house");
            compare(theme.motionDessert, "marshmallow");
            compare(theme.reducedMotion, true);
            compare(theme.fades, false);
            compare(theme.flavour, "Mint");
            compare(theme.memo, "keep");
            compare(TestFileStore.writes.length, 0, "loading never rewrites a legacy file");
            compare(theme.normalized({animationScale: 0}).animationsEnabled, false);
            compare(theme.normalized({animationScale: 0, animationsEnabled: true}).animationsEnabled, true);
            compare(theme.normalized({animationScale: 2, speed: 1.8}).speed, 1.8, "explicit speed wins");
        }

        function test_invalid_inputs_and_corrupt_file_are_bounded() {
            const theme = config("{broken");
            verify(theme.settingsMessage.length > 0);
            compare(TestFileStore.files[theme.settingsPath], "{broken");
            compare(theme.normalized(null).speed, 1);
            compare(theme.normalized([]).motionBase, "house");
            const safe = theme.normalized({motionBase: "unknown", motionDessert: {}, motionDistance: 999,
                speed: NaN, motionStrength: Infinity, motionOverrides: {elasticity: 999, damping: -1,
                    follow: "fast", unknown: 100, reducedMotion: false, entryStyle: "unknown", ambientEnabled: false}});
            compare(safe.motionBase, "house");
            compare(safe.motionDessert, "marshmallow");
            compare(safe.motionDistance, 48);
            compare(safe.speed, 1);
            compare(safe.motionStrength, 1);
            compare(safe.motionOverrides.elasticity, 2);
            compare(safe.motionOverrides.damping, 0);
            compare(safe.motionOverrides.follow, undefined);
            compare(safe.motionOverrides.unknown, undefined);
            compare(safe.motionOverrides.reducedMotion, undefined);
            compare(safe.motionOverrides.entryStyle, undefined);
            compare(safe.motionOverrides.ambientEnabled, false);
        }

        function test_base_and_dessert_compose_independently() {
            const theme = config();
            const motion = style(theme, "sheet");
            const baseTimes = [];
            for (const base of Motion.bases) {
                verify(theme.applyStyle(base.id));
                baseTimes.push(motion.duration("enter"));
                for (const dessert of Motion.desserts) {
                    verify(theme.applyDessert(dessert.id));
                    compare(theme.motionBase, base.id);
                    verify(motion.duration("enter") > motion.duration("press"));
                    verify(motion.travel >= 0 && motion.travel <= 64);
                    verify(motion.pressedScale >= 0.84 && motion.pressedScale <= 1);
                    const curve = motion.bezierCurve("enter");
                    compare(curve.length % 6, 0);
                    compare(curve[curve.length - 2], 1);
                    compare(curve[curve.length - 1], 1);
                    verify(curve.every(Number.isFinite));
                }
                theme.applyDessert("marshmallow");
            }
            verify(new Set(baseTimes).size >= 4, "bases supply measurably different timing");
            theme.applyStyle("house");
            theme.applyDessert("jelly");
            const jelly = [motion.stretch, motion.overshoot, motion.duration("release")];
            theme.applyDessert("sorbet");
            verify(jelly[0] > motion.stretch * 2);
            verify(jelly[1] > motion.overshoot * 2);
            verify(jelly[2] > motion.duration("release"));
        }

        function test_controls_change_the_resolved_effects() {
            const theme = config();
            const motion = style(theme, "controls");
            const travel = motion.travel;
            theme.setMotionOption("motionDistance", 24);
            verify(motion.travel > travel);
            theme.setMotionOption("pressDepth", 0);
            compare(motion.pressDepth, 0);
            theme.setMotionOption("follow", 0);
            compare(motion.follow, 0);
            theme.setMotionOption("stretch", 0);
            compare(motion.pressedScale, 1);
            compare(motion.entryScale, 1);
            theme.setMotionOption("elasticity", 2);
            theme.setMotionOption("damping", 0);
            const bounce = motion.overshoot;
            theme.setMotionOption("damping", 1);
            verify(motion.overshoot < bounce);
            theme.setMotionOption("elasticity", 0);
            compare(motion.overshoot, 0);
            theme.setMotionOption("opacity", 0.4);
            fuzzyCompare(motion.entryOpacity, 0.6, 0.001);
            theme.setMotionOption("curve", "spring");
            const springCurve = JSON.stringify(motion.bezierCurve("release"));
            theme.setMotionOption("curve", "snappy");
            verify(JSON.stringify(motion.bezierCurve("release")) !== springCurve);
            theme.setMotionOption("curve", "auto");
            compare(theme.motionValue("curve"), "auto");
            compare(motion.easing("release"), Easing.BezierSpline);
            verify(!theme.setMotionOption("unknown", 2));
            verify(!theme.setMotionOption("speed", "2"));
        }

        function test_actual_qt_animation_preserves_selected_spring_and_monotonic_curves() {
            failOnWarning(/.?/);
            const theme = config();
            theme.applyStyle("oneui");
            theme.applyDessert("jelly");
            theme.setMotionOption("elasticity", 2);
            theme.setMotionOption("damping", 0);
            const probe = createTemporaryObject(animationFactory, root, {theme: theme});
            verify(probe !== null);
            for (const choice of ["auto", "spring", "snappy", "smooth"]) {
                theme.setMotionOption("curve", choice);
                compare(probe.actualEasing, Easing.BezierSpline, "the actual Qt animation uses the promised representation");
                probe.play();
                let maximum = 0;
                let previous = 0;
                for (let sample = 0; sample < 30 && probe.running; sample++) {
                    wait(10);
                    const progress = probe.progress;
                    maximum = Math.max(maximum, progress);
                    if (choice === "snappy" || choice === "smooth") {
                        verify(progress >= previous - 0.001, "non-spring curves never reverse");
                        verify(progress <= 1.001, "non-spring curves never overshoot");
                    }
                    previous = progress;
                }
                compare(probe.running, false);
                compare(probe.progress, 1);
                if (choice === "spring") verify(maximum > 1.05, "spring overshoot reaches the actual animated property");
            }
        }

        function test_entry_exit_styles_and_stagger_are_bounded() {
            const theme = config();
            const motion = style(theme, "launcher");
            theme.setMotionOption("entryStyle", "slide");
            verify(motion.entryX > 0);
            compare(motion.entryY, 0);
            theme.setMotionOption("entryStyle", "zoom");
            compare(motion.entryX, 0);
            compare(motion.entryY, 0);
            verify(motion.entryScale < 1);
            theme.setMotionOption("exitStyle", "shrink");
            compare(motion.exitX, 0);
            compare(motion.exitY, 0);
            verify(motion.exitScale < 1);
            theme.setMotionOption("entryStyle", "fade");
            theme.setMotionOption("speed", 0.5);
            theme.setMotionOption("launcherFactor", 2);
            compare(motion.entryScale, 1);
            compare(motion.entryX, 0);
            compare(motion.entryY, 0);
            compare(motion.duration("enter"), motion.duration("fade"));
            theme.setOption("fades", false);
            compare(motion.duration("enter"), 0, "fade-only style without fading finishes immediately");
            theme.setOption("fades", true);
            theme.setMotionOption("stagger", 60);
            theme.setMotionOption("speed", 0.5);
            compare(motion.stagger(0), 0);
            verify(motion.stagger(1) > 0);
            verify(motion.stagger(1000) <= 180);
            compare(motion.stagger(-5), 0);
            theme.setMotionOption("stagger", 0);
            compare(motion.stagger(3), 0);
        }

        function test_channel_tuning_does_not_change_other_surfaces() {
            const theme = config();
            const sheet = style(theme, "sheet");
            const dock = style(theme, "dock");
            const oldSheet = sheet.duration("enter");
            const oldDock = dock.duration("enter");
            theme.setMotionOption("sheetFactor", 2);
            compare(sheet.duration("enter"), oldSheet * 2);
            compare(dock.duration("enter"), oldDock);
            theme.setMotionOption("speed", 2);
            compare(sheet.duration("enter"), oldSheet);
            compare(dock.duration("enter"), Math.round(oldDock / 2));
        }

        function test_reduced_motion_and_disabled_modes_are_authoritative() {
            const theme = config();
            const motion = style(theme, "ambient");
            verify(motion.ambient);
            theme.setMotionOption("ambientEnabled", false);
            compare(motion.ambient, false);
            compare(motion.ambientAmplitude, 0);
            compare(motion.duration("ambient"), 0);
            verify(motion.spatial, "ambient switch leaves ordinary transitions available");
            theme.setMotionOption("ambientEnabled", true);
            theme.setOption("reducedMotion", true);
            theme.applyStyle("oneui");
            theme.applyDessert("jelly");
            theme.setMotionOption("elasticity", 2);
            theme.setMotionOption("speed", 0.5);
            compare(motion.spatial, false);
            compare(motion.travel, 0);
            compare(motion.pressDepth, 0);
            compare(motion.follow, 0);
            compare(motion.stretch, 0);
            compare(motion.entryScale, 1);
            compare(motion.exitScale, 1);
            compare(motion.overshoot, 0);
            compare(motion.stagger(3), 0);
            compare(motion.ambient, false);
            verify(motion.duration("enter") > 0 && motion.duration("enter") <= 120);
            theme.setOption("fades", false);
            compare(motion.duration("enter"), 0, "no invisible close delay without geometric motion or fades");
            compare(motion.entryOpacity, 1);
            theme.setOption("animationsEnabled", false);
            for (const role of Motion.roles) compare(motion.duration(role), 0);
        }

        function test_legacy_mock_themes_keep_their_duration_contract() {
            const motion = style(legacyTheme, "sheet");
            compare(motion.duration("enter"), 60);
            verify(motion.spatial);
            legacyTheme.travel = 0;
            compare(motion.spatial, false);
            compare(motion.entryY, 0);
            compare(motion.duration("enter"), 60);
            legacyTheme.motionEnabled = false;
            compare(motion.duration("enter"), 0);
            compare(motion.entryOpacity, 1);
        }

        function test_reset_preserves_accessibility_and_unrelated_settings() {
            const theme = config({animationsEnabled: false, reducedMotion: true, fades: false,
                                  flavour: "Mint", memo: "keep", touchGesturesEnabled: false});
            theme.applyStyle("apple");
            theme.applyDessert("jelly");
            theme.setMotionOption("stretch", 1.5);
            theme.setMotionOption("speed", 1.8);
            verify(theme.motionCustomized);
            theme.resetMotionOverrides();
            compare(theme.motionBase, "apple");
            compare(theme.motionDessert, "jelly");
            compare(theme.motionCustomized, false);
            theme.resetMotion();
            compare(theme.motionBase, "house");
            compare(theme.motionDessert, "marshmallow");
            compare(theme.animationsEnabled, false);
            compare(theme.reducedMotion, true);
            compare(theme.fades, false);
            compare(theme.flavour, "Mint");
            compare(theme.memo, "keep");
            compare(theme.touchGesturesEnabled, false);
        }

        function test_saved_recipes_round_trip_without_accessibility_overrides() {
            const theme = config();
            theme.applyStyle("material");
            theme.applyDessert("mochi");
            theme.setMotionOption("follow", 1.5);
            theme.setMotionOption("speed", 1.6);
            verify(theme.saveMotionRecipe("  내가 만든 조합  "));
            compare(theme.motionRecipes[0].name, "내가 만든 조합");
            theme.resetMotion();
            theme.setOption("reducedMotion", true);
            theme.setOption("animationsEnabled", false);
            theme.setOption("memo", "unchanged");
            verify(theme.applyMotionRecipe(0));
            compare(theme.motionBase, "material");
            compare(theme.motionDessert, "mochi");
            compare(theme.motionValue("follow"), 1.5);
            compare(theme.speed, 1.6);
            compare(theme.reducedMotion, true);
            compare(theme.animationsEnabled, false);
            compare(theme.memo, "unchanged");
            const saved = JSON.parse(TestFileStore.files[theme.settingsPath]);
            compare(saved.motionRecipes[0].motionOverrides.follow, 1.5);
            compare(saved.motionRecipes[0].reducedMotion, undefined);
            const loaded = config(saved);
            compare(loaded.motionRecipes[0].name, "내가 만든 조합");
            verify(loaded.applyMotionRecipe(0));
            compare(loaded.speed, 1.6);
        }

        function test_recipe_capacity_names_and_invalid_indices() {
            const theme = config();
            verify(!theme.saveMotionRecipe(" "));
            for (let index = 0; index < 4; index++) verify(theme.saveMotionRecipe("조합 " + index));
            compare(theme.motionRecipes.length, 4);
            verify(!theme.saveMotionRecipe("다섯째"));
            theme.applyDessert("sorbet");
            verify(theme.saveMotionRecipe("조합 1"));
            compare(theme.motionRecipes.length, 4);
            compare(theme.motionRecipes[1].motionDessert, "sorbet");
            verify(!theme.applyMotionRecipe(4));
            verify(!theme.applyMotionRecipe(0.5));
            verify(!theme.removeMotionRecipe(-1));
            verify(theme.removeMotionRecipe(0));
            compare(theme.motionRecipes.length, 3);
            verify(theme.saveMotionRecipe("a".repeat(90)));
            compare(theme.motionRecipes[3].name.length, 40);
        }

        function test_fast_changes_are_serialized_without_losing_fields() {
            const theme = config();
            TestFileStore.deferWrites = true;
            theme.applyStyle("apple");
            theme.applyDessert("jelly");
            theme.setMotionOption("elasticity", 1.8);
            theme.setOption("memo", "also kept");
            compare(TestFileStore.pending.length, 1);
            compare(TestFileStore.writes.length, 1);
            compare(theme.motionBase, "house", "unconfirmed writes are not applied");
            TestFileStore.finishOne();
            compare(theme.motionBase, "apple");
            // The shared settings queue yields after its commit signal so
            // observers see the durable snapshot before the next write starts.
            tryVerify(() => TestFileStore.pending.length === 1);
            TestFileStore.finishOne();
            compare(TestFileStore.pending.length, 0);
            compare(theme.motionDessert, "jelly");
            compare(theme.motionValue("elasticity"), 1.8);
            compare(theme.memo, "also kept");
            const saved = JSON.parse(TestFileStore.files[theme.settingsPath]);
            compare(saved.motionBase, "apple");
            compare(saved.motionDessert, "jelly");
            compare(saved.memo, "also kept");
        }

        function test_failed_write_does_not_apply_or_leave_a_stale_queue() {
            const theme = config();
            TestFileStore.deferWrites = true;
            theme.applyStyle("apple");
            theme.applyDessert("jelly");
            TestFileStore.failWrites = true;
            TestFileStore.finishOne();
            compare(theme.motionBase, "house");
            compare(theme.motionDessert, "marshmallow");
            compare(theme.pendingOptions, null);
            compare(theme.queuedOptions, null);
            verify(theme.settingsMessage.length > 0);
            TestFileStore.failWrites = false;
            theme.applyDessert("mochi");
            TestFileStore.finishOne();
            compare(theme.motionDessert, "mochi");
            compare(theme.motionBase, "house");
        }
    }
}
