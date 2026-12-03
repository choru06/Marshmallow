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
            failOnWarning(/.?/);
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

        function settle(theme) {
            wait(0);
            tryCompare(theme, "savingSettings", false);
            compare(TestFileStore.reentrantOperations, 0, "native FileView callbacks are never reentered");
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

        function test_unreadable_settings_are_never_replaced_by_an_edit() {
            TestFileStore.failReads = true;
            const original = JSON.stringify({memo: "keep my notes", tasks: [{id: "keep", text: "keep my task", done: false}]});
            const theme = config(original);
            const accepted = theme.setOption("flavour", "Mint");
            wait(0);
            compare(TestFileStore.files[theme.settingsPath], original);
            verify(!accepted);
            verify(!theme.settingsWritable);
            verify(!theme.setOption("memo", "new note"));
            compare(TestFileStore.writes.length, 0);
            verify(theme.settingsMessage.indexOf("읽을 수") >= 0, "keep the actual read error after refused edits");
        }

        function test_corrupt_settings_are_preserved_after_preference_changes_data() {
            return [
                {tag: "truncated-object", raw: '{"memo":"recover this note","tasks":['},
                {tag: "null-root", raw: "null"},
                {tag: "array-root", raw: '[{"memo":"recover this note"}]'},
                {tag: "scalar-root", raw: '"recover this note"'}
            ];
        }

        function test_corrupt_settings_are_preserved_after_preference_changes(data) {
            const theme = config(data.raw);
            const diagnostic = theme.settingsMessage;
            const accepted = theme.setOption("flavour", "Mint");
            wait(0);
            compare(TestFileStore.files[theme.settingsPath], data.raw);
            verify(!accepted);
            verify(!theme.settingsWritable);
            verify(!theme.resetCustomization());
            compare(TestFileStore.writes.length, 0);
            compare(theme.settingsMessage, diagnostic);
        }

        function test_missing_settings_can_be_created_normally() {
            const theme = config();
            verify(theme.settingsWritable);
            verify(theme.setOptions({memo: "my first note", flavour: "Mint"}));
            settle(theme);
            compare(JSON.parse(TestFileStore.files[theme.settingsPath]).memo, "my first note");
            compare(theme.flavour, "Mint");
        }

        function test_repaired_settings_can_be_edited_after_restart() {
            const damaged = config('{"memo":"recover this note",');
            verify(!damaged.settingsWritable);
            const recovered = config({memo: "recover this note", tasks: [{id: "kept", text: "keep this task", done: true}]});
            verify(recovered.settingsWritable);
            verify(recovered.setOption("flavour", "Mint"));
            settle(recovered);
            const saved = JSON.parse(TestFileStore.files[recovered.settingsPath]);
            compare(saved.memo, "recover this note");
            compare(saved.tasks[0].text, "keep this task");
            compare(saved.tasks[0].done, true);
            verify(!damaged.settingsWritable, "an old default-valued instance must not resume writing");
        }

        function test_base_and_dessert_compose_independently() {
            const theme = config();
            const motion = style(theme, "sheet");
            const baseTimes = [];
            for (const base of Motion.bases) {
                verify(theme.applyStyle(base.id));
                settle(theme);
                baseTimes.push(motion.duration("enter"));
                for (const dessert of Motion.desserts) {
                    verify(theme.applyDessert(dessert.id));
                    settle(theme);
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
                settle(theme);
            }
            verify(new Set(baseTimes).size >= 4, "bases supply measurably different timing");
            theme.applyStyle("house");
            settle(theme);
            theme.applyDessert("jelly");
            settle(theme);
            const jelly = [motion.stretch, motion.overshoot, motion.duration("release")];
            theme.applyDessert("sorbet");
            settle(theme);
            verify(jelly[0] > motion.stretch * 2);
            verify(jelly[1] > motion.overshoot * 2);
            verify(jelly[2] > motion.duration("release"));
        }

        function test_controls_change_the_resolved_effects() {
            const theme = config();
            const motion = style(theme, "controls");
            const travel = motion.travel;
            theme.setMotionOption("motionDistance", 24);
            settle(theme);
            verify(motion.travel > travel);
            theme.setMotionOption("pressDepth", 0);
            settle(theme);
            compare(motion.pressDepth, 0);
            theme.setMotionOption("follow", 0);
            settle(theme);
            compare(motion.follow, 0);
            theme.setMotionOption("stretch", 0);
            settle(theme);
            compare(motion.pressedScale, 1);
            compare(motion.entryScale, 1);
            theme.setMotionOption("elasticity", 2);
            settle(theme);
            theme.setMotionOption("damping", 0);
            settle(theme);
            const bounce = motion.overshoot;
            theme.setMotionOption("damping", 1);
            settle(theme);
            verify(motion.overshoot < bounce);
            theme.setMotionOption("elasticity", 0);
            settle(theme);
            compare(motion.overshoot, 0);
            theme.setMotionOption("opacity", 0.4);
            settle(theme);
            fuzzyCompare(motion.entryOpacity, 0.6, 0.001);
            theme.setMotionOption("curve", "spring");
            settle(theme);
            const springCurve = JSON.stringify(motion.bezierCurve("release"));
            theme.setMotionOption("curve", "snappy");
            settle(theme);
            verify(JSON.stringify(motion.bezierCurve("release")) !== springCurve);
            theme.setMotionOption("curve", "auto");
            settle(theme);
            compare(theme.motionValue("curve"), "auto");
            compare(motion.easing("release"), Easing.BezierSpline);
            verify(!theme.setMotionOption("unknown", 2));
            settle(theme);
            verify(!theme.setMotionOption("speed", "2"));
            settle(theme);
        }

        function test_actual_qt_animation_preserves_selected_spring_and_monotonic_curves() {
            failOnWarning(/.?/);
            const theme = config();
            theme.applyStyle("oneui");
            settle(theme);
            theme.applyDessert("jelly");
            settle(theme);
            theme.setMotionOption("elasticity", 2);
            settle(theme);
            theme.setMotionOption("damping", 0);
            settle(theme);
            const probe = createTemporaryObject(animationFactory, root, {theme: theme});
            verify(probe !== null);
            for (const choice of ["auto", "spring", "snappy", "smooth"]) {
                theme.setMotionOption("curve", choice);
                settle(theme);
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
            settle(theme);
            verify(motion.entryX > 0);
            compare(motion.entryY, 0);
            theme.setMotionOption("entryStyle", "zoom");
            settle(theme);
            compare(motion.entryX, 0);
            compare(motion.entryY, 0);
            verify(motion.entryScale < 1);
            theme.setMotionOption("exitStyle", "shrink");
            settle(theme);
            compare(motion.exitX, 0);
            compare(motion.exitY, 0);
            verify(motion.exitScale < 1);
            theme.setMotionOption("entryStyle", "fade");
            settle(theme);
            theme.setMotionOption("speed", 0.5);
            settle(theme);
            theme.setMotionOption("launcherFactor", 2);
            settle(theme);
            compare(motion.entryScale, 1);
            compare(motion.entryX, 0);
            compare(motion.entryY, 0);
            compare(motion.duration("enter"), motion.duration("fade"));
            theme.setOption("fades", false);
            settle(theme);
            compare(motion.duration("enter"), 0, "fade-only style without fading finishes immediately");
            theme.setOption("fades", true);
            settle(theme);
            theme.setMotionOption("stagger", 60);
            settle(theme);
            theme.setMotionOption("speed", 0.5);
            settle(theme);
            compare(motion.stagger(0), 0);
            verify(motion.stagger(1) > 0);
            verify(motion.stagger(1000) <= 180);
            compare(motion.stagger(-5), 0);
            theme.setMotionOption("stagger", 0);
            settle(theme);
            compare(motion.stagger(3), 0);
        }

        function test_channel_tuning_does_not_change_other_surfaces() {
            const theme = config();
            const sheet = style(theme, "sheet");
            const dock = style(theme, "dock");
            const oldSheet = sheet.duration("enter");
            const oldDock = dock.duration("enter");
            theme.setMotionOption("sheetFactor", 2);
            settle(theme);
            compare(sheet.duration("enter"), oldSheet * 2);
            compare(dock.duration("enter"), oldDock);
            theme.setMotionOption("speed", 2);
            settle(theme);
            compare(sheet.duration("enter"), oldSheet);
            compare(dock.duration("enter"), Math.round(oldDock / 2));
        }

        function test_reduced_motion_and_disabled_modes_are_authoritative() {
            const theme = config();
            const motion = style(theme, "ambient");
            verify(motion.ambient);
            theme.setMotionOption("ambientEnabled", false);
            settle(theme);
            compare(motion.ambient, false);
            compare(motion.ambientAmplitude, 0);
            compare(motion.duration("ambient"), 0);
            verify(motion.spatial, "ambient switch leaves ordinary transitions available");
            theme.setMotionOption("ambientEnabled", true);
            settle(theme);
            theme.setOption("reducedMotion", true);
            settle(theme);
            theme.applyStyle("oneui");
            settle(theme);
            theme.applyDessert("jelly");
            settle(theme);
            theme.setMotionOption("elasticity", 2);
            settle(theme);
            theme.setMotionOption("speed", 0.5);
            settle(theme);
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
            settle(theme);
            compare(motion.duration("enter"), 0, "no invisible close delay without geometric motion or fades");
            compare(motion.entryOpacity, 1);
            theme.setOption("animationsEnabled", false);
            settle(theme);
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
            settle(theme);
            theme.applyDessert("jelly");
            settle(theme);
            theme.setMotionOption("stretch", 1.5);
            settle(theme);
            theme.setMotionOption("speed", 1.8);
            settle(theme);
            verify(theme.motionCustomized);
            theme.resetMotionOverrides();
            settle(theme);
            compare(theme.motionBase, "apple");
            compare(theme.motionDessert, "jelly");
            compare(theme.motionCustomized, false);
            theme.resetMotion();
            settle(theme);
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
            settle(theme);
            theme.applyDessert("mochi");
            settle(theme);
            theme.setMotionOption("follow", 1.5);
            settle(theme);
            theme.setMotionOption("speed", 1.6);
            settle(theme);
            verify(theme.saveMotionRecipe("  내가 만든 조합  "));
            settle(theme);
            compare(theme.motionRecipes[0].name, "내가 만든 조합");
            theme.resetMotion();
            settle(theme);
            theme.setOption("reducedMotion", true);
            settle(theme);
            theme.setOption("animationsEnabled", false);
            settle(theme);
            theme.setOption("memo", "unchanged");
            settle(theme);
            verify(theme.applyMotionRecipe(0));
            settle(theme);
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
            settle(loaded);
            compare(loaded.speed, 1.6);
        }

        function test_recipe_capacity_names_and_invalid_indices() {
            const theme = config();
            verify(!theme.saveMotionRecipe(" "));
            settle(theme);
            for (let index = 0; index < 4; index++) verify(theme.saveMotionRecipe("조합 " + index));
            settle(theme);
            compare(theme.motionRecipes.length, 4);
            verify(!theme.saveMotionRecipe("다섯째"));
            settle(theme);
            theme.applyDessert("sorbet");
            settle(theme);
            verify(theme.saveMotionRecipe("조합 1"));
            settle(theme);
            compare(theme.motionRecipes.length, 4);
            compare(theme.motionRecipes[1].motionDessert, "sorbet");
            verify(!theme.applyMotionRecipe(4));
            settle(theme);
            verify(!theme.applyMotionRecipe(0.5));
            settle(theme);
            verify(!theme.removeMotionRecipe(-1));
            settle(theme);
            verify(theme.removeMotionRecipe(0));
            settle(theme);
            compare(theme.motionRecipes.length, 3);
            verify(theme.saveMotionRecipe("a".repeat(90)));
            settle(theme);
            compare(theme.motionRecipes[3].name.length, 40);
        }

        function test_fast_changes_are_serialized_without_losing_fields() {
            const theme = config();
            TestFileStore.deferWrites = true;
            theme.applyStyle("apple");
            wait(0);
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
            compare(TestFileStore.reentrantOperations, 0);
            compare(theme.savingSettings, false);
        }

        function test_failed_write_does_not_apply_and_same_text_retry_reaches_disk() {
            const theme = config();
            theme.setOption("memo", "kept on disk");
            settle(theme);
            TestFileStore.failWrites = true;
            theme.applyStyle("apple");
            settle(theme);
            compare(theme.motionBase, "house");
            compare(theme.pendingOptions, null);
            compare(theme.queuedOptions, null);
            compare(theme.canUndoMotion, false);
            verify(theme.settingsMessage.length > 0);
            compare(JSON.parse(TestFileStore.files[theme.settingsPath]).motionBase, "house");
            const attempts = TestFileStore.writes.length;
            TestFileStore.failWrites = false;
            theme.applyStyle("apple");
            settle(theme);
            compare(theme.motionBase, "apple");
            compare(TestFileStore.writes.length, attempts + 1, "same attempted text is retried after cache recovery");
            compare(JSON.parse(TestFileStore.files[theme.settingsPath]).motionBase, "apple");
            compare(TestFileStore.noopWrites, 0);
            compare(theme.settingsMessage, "");
            verify(theme.canUndoMotion);
        }

        function test_duplicate_saved_preset_does_not_stall_later_edits_or_add_history() {
            const theme = config();
            theme.applyStyle("apple");
            settle(theme);
            const writes = TestFileStore.writes.length;
            const history = theme.undoMotionStack.length;
            theme.applyStyle("apple");
            settle(theme);
            compare(TestFileStore.writes.length, writes);
            compare(TestFileStore.noopWrites, 0, "Config acknowledges identical cached text itself");
            compare(theme.undoMotionStack.length, history);
            theme.applyDessert("jelly");
            settle(theme);
            compare(theme.motionDessert, "jelly");
            compare(JSON.parse(TestFileStore.files[theme.settingsPath]).motionDessert, "jelly");
            theme.resetMotion();
            settle(theme);
            const afterReset = TestFileStore.writes.length;
            theme.resetMotion();
            settle(theme);
            compare(TestFileStore.writes.length, afterReset);
            theme.setMotionOption("speed", 1.4);
            settle(theme);
            compare(theme.speed, 1.4);
        }

        function test_returning_to_the_inflight_snapshot_needs_no_second_write() {
            const theme = config();
            TestFileStore.deferWrites = true;
            theme.applyStyle("apple");
            wait(0);
            compare(TestFileStore.pending.length, 1);
            theme.applyDessert("jelly");
            theme.applyDessert("marshmallow");
            TestFileStore.finishOne();
            settle(theme);
            compare(TestFileStore.writes.length, 1);
            compare(TestFileStore.noopWrites, 0);
            compare(theme.motionBase, "apple");
            compare(theme.motionDessert, "marshmallow");
            compare(theme.undoMotionStack.length, 1);
        }

        function test_failed_write_discards_queued_fields_and_leaves_no_history() {
            // Main's shared queue drops edits composed over a failed snapshot;
            // a later edit starts from the last state that reached the disk.
            const theme = config();
            TestFileStore.deferWrites = true;
            theme.applyStyle("apple");
            wait(0);
            theme.applyDessert("jelly");
            theme.setOption("memo", "latest edit");
            TestFileStore.failWrites = true;
            TestFileStore.finishOne();
            compare(theme.motionBase, "house");
            compare(theme.undoMotionStack.length, 0);
            compare(theme.queuedOptions, null);
            verify(theme.settingsMessage.length > 0);
            TestFileStore.failWrites = false;
            TestFileStore.deferWrites = false;
            settle(theme);
            compare(theme.motionDessert, "marshmallow");
            verify(theme.memo !== "latest edit");
            verify(theme.applyDessert("jelly"));
            settle(theme);
            compare(theme.motionBase, "house");
            compare(theme.motionDessert, "jelly");
            compare(theme.undoMotionStack.length, 1, "the failed intermediate state is absent from history");
            compare(TestFileStore.writes.length, 2);
        }

        function test_same_text_retry_waits_for_failed_cache_recovery() {
            const theme = config();
            TestFileStore.deferReads = true;
            TestFileStore.failWrites = true;
            theme.applyStyle("apple");
            tryVerify(() => TestFileStore.pendingReads.length === 1);
            compare(theme.motionBase, "house");
            compare(TestFileStore.writes.length, 1);
            verify(theme.savingSettings);
            TestFileStore.failWrites = false;
            theme.applyStyle("apple");
            wait(20);
            compare(TestFileStore.writes.length, 1, "retry does not race the stale failed-write cache");
            TestFileStore.finishRead();
            settle(theme);
            compare(theme.motionBase, "apple");
            compare(TestFileStore.writes.length, 2);
            compare(TestFileStore.noopWrites, 0);
        }

        function test_coalesced_motion_commit_has_one_history_entry_and_blocks_undo_while_pending() {
            const theme = config();
            theme.applyStyle("apple");
            settle(theme);
            TestFileStore.deferWrites = true;
            const writes = TestFileStore.writes.length;
            // The first edit is written at once; later edits coalesce behind it.
            theme.applyStyle("oneui");
            theme.applyDessert("mochi");
            theme.setMotionOption("speed", 1.6);
            theme.setMotionOption("elasticity", 1.5);
            theme.setOption("memo", "keep this");
            verify(theme.savingSettings);
            verify(!theme.canUndoMotion);
            verify(!theme.undoMotion());
            verify(!theme.redoMotion());
            wait(0);
            compare(TestFileStore.writes.length, writes + 1);
            compare(theme.undoMotionStack.length, 1);
            TestFileStore.finishOne();
            tryVerify(() => TestFileStore.pending.length === 1);
            compare(TestFileStore.writes.length, writes + 2, "four queued edits share a single write");
            TestFileStore.finishOne();
            settle(theme);
            compare(theme.undoMotionStack.length, 3);
            TestFileStore.deferWrites = false;
            verify(theme.undoMotion());
            settle(theme);
            compare(theme.motionBase, "oneui");
            compare(theme.motionDessert, "marshmallow");
            compare(theme.speed, 1);
            compare(theme.motionValue("elasticity"), 1);
            compare(theme.memo, "keep this");
            verify(theme.undoMotion());
            settle(theme);
            compare(theme.motionBase, "apple");
            verify(theme.redoMotion());
            settle(theme);
            verify(theme.redoMotion());
            settle(theme);
            compare(theme.motionBase, "oneui");
            compare(theme.motionDessert, "mochi");
            compare(theme.speed, 1.6);
            compare(theme.motionValue("elasticity"), 1.5);
        }

        function test_motion_history_preserves_accessibility_other_settings_and_recipe_library() {
            const theme = config({motionBase: "apple", reducedMotion: true, animationsEnabled: false, fades: false});
            verify(!theme.canUndoMotion);
            theme.applyDessert("jelly");
            settle(theme);
            theme.setOption("flavour", "Mint");
            theme.setOption("memo", "unrelated");
            theme.saveMotionRecipe("남겨 둘 조합");
            settle(theme);
            compare(theme.undoMotionStack.length, 1);
            const recipes = JSON.stringify(theme.motionRecipes);
            verify(theme.undoMotion());
            settle(theme);
            compare(theme.motionBase, "apple");
            compare(theme.motionDessert, "marshmallow");
            compare(theme.reducedMotion, true);
            compare(theme.animationsEnabled, false);
            compare(theme.fades, false);
            compare(theme.flavour, "Mint");
            compare(theme.memo, "unrelated");
            compare(JSON.stringify(theme.motionRecipes), recipes);
            verify(theme.redoMotion());
            settle(theme);
            compare(theme.motionDessert, "jelly");
            compare(theme.reducedMotion, true);
            compare(theme.animationsEnabled, false);
            compare(theme.fades, false);
            compare(JSON.stringify(theme.motionRecipes), recipes);
            const stored = JSON.parse(TestFileStore.files[theme.settingsPath]);
            compare(stored.undoMotionStack, undefined);
            compare(stored.redoMotionStack, undefined);
            const restarted = config(stored);
            compare(restarted.motionDessert, "jelly");
            compare(restarted.canUndoMotion, false);
            compare(restarted.canRedoMotion, false);
        }

        function test_unrelated_changes_preserve_redo_and_new_motion_starts_a_new_branch() {
            const theme = config();
            theme.applyStyle("apple");
            settle(theme);
            verify(theme.undoMotion());
            settle(theme);
            verify(theme.canRedoMotion);
            theme.setOption("memo", "not part of history");
            settle(theme);
            verify(theme.canRedoMotion);
            theme.setMotionOption("stretch", 1.4);
            settle(theme);
            verify(!theme.canRedoMotion);
            verify(!theme.redoMotion());
            verify(theme.undoMotion());
            settle(theme);
            compare(theme.motionBase, "house");
            compare(theme.motionValue("stretch"), 1);
            compare(theme.memo, "not part of history");
        }

        function test_failed_undo_keeps_history_until_a_retry_succeeds() {
            const theme = config();
            theme.applyStyle("apple");
            settle(theme);
            theme.applyDessert("jelly");
            settle(theme);
            TestFileStore.failWrites = true;
            verify(theme.undoMotion());
            settle(theme);
            compare(theme.motionDessert, "jelly");
            compare(theme.undoMotionStack.length, 2);
            compare(theme.redoMotionStack.length, 0);
            verify(theme.canUndoMotion);
            TestFileStore.failWrites = false;
            verify(theme.undoMotion());
            settle(theme);
            compare(theme.motionDessert, "marshmallow");
            compare(theme.undoMotionStack.length, 1);
            compare(theme.redoMotionStack.length, 1);
            compare(TestFileStore.noopWrites, 0);
        }

        function test_failed_undo_discards_a_queued_edit_and_keeps_history() {
            // A failed write discards every edit composed over it (shared
            // settings queue semantics), so the user retries the undo itself.
            const theme = config();
            theme.applyStyle("apple");
            settle(theme);
            theme.applyDessert("jelly");
            settle(theme);
            TestFileStore.deferWrites = true;
            verify(theme.undoMotion());
            wait(0);
            theme.setOption("memo", "arrived during undo");
            TestFileStore.failWrites = true;
            TestFileStore.finishOne();
            compare(theme.undoMotionStack.length, 2);
            compare(theme.redoMotionStack.length, 0);
            compare(theme.queuedOptions, null);
            TestFileStore.failWrites = false;
            TestFileStore.deferWrites = false;
            settle(theme);
            compare(theme.motionDessert, "jelly");
            verify(theme.memo !== "arrived during undo");
            verify(theme.undoMotion());
            settle(theme);
            compare(theme.motionDessert, "marshmallow");
            compare(theme.undoMotionStack.length, 1);
            compare(theme.redoMotionStack.length, 1);
            compare(TestFileStore.noopWrites, 0);
        }

        function test_unrelated_edit_queued_behind_an_undo_keeps_one_history_step() {
            const theme = config();
            theme.applyStyle("apple");
            settle(theme);
            theme.applyDessert("jelly");
            settle(theme);
            TestFileStore.deferWrites = true;
            verify(theme.undoMotion());
            wait(0);
            theme.setOption("memo", "arrived during undo");
            TestFileStore.finishOne();
            tryVerify(() => TestFileStore.pending.length === 1);
            TestFileStore.finishOne();
            TestFileStore.deferWrites = false;
            settle(theme);
            compare(theme.motionDessert, "marshmallow");
            compare(theme.memo, "arrived during undo");
            compare(theme.undoMotionStack.length, 1);
            compare(theme.redoMotionStack.length, 1);
        }

        function test_motion_history_is_bounded_to_twenty_successful_steps() {
            const theme = config();
            for (let index = 0; index < 22; index++) {
                theme.setMotionOption("speed", 1.01 + index * 0.02);
                settle(theme);
            }
            compare(theme.undoMotionStack.length, 20);
            let undone = 0;
            while (theme.canUndoMotion && undone < 22) {
                verify(theme.undoMotion());
                settle(theme);
                undone++;
            }
            compare(undone, 20);
            compare(theme.redoMotionStack.length, 20);
            let redone = 0;
            while (theme.canRedoMotion && redone < 22) {
                verify(theme.redoMotion());
                settle(theme);
                redone++;
            }
            compare(redone, 20);
            fuzzyCompare(theme.speed, 1.43, 0.0001);
        }
    }
}
