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
    Component { id: kineticFactory; Shell.KineticDriver {} }
    Component { id: transitionFactory; Shell.MotionTransition {} }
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

        function test_shared_profiles_follow_live_settings_and_channel() {
            const theme = config({motionOverrides: {curve: "physics"}});
            const first = style(theme, "controls");
            const second = style(theme, "controls");
            const ambient = style(theme, "island");
            verify(first.resolved === second.resolved, "same channel shares its recipe");
            verify(ambient.resolved === theme.resolveMotionProfile("mascot"), "aliases share ambient");
            compare(JSON.stringify(first.resolved), JSON.stringify(Motion.resolve(theme, "controls")));
            const before = first.resolved;
            const signature = first.signature;
            verify(theme.setMotionOption("gestureSpring", 1.6));
            settle(theme);
            verify(first.resolved !== before);
            verify(first.resolved === second.resolved);
            verify(first.signature !== signature);
            compare(first.resolved.gestureSpring, 1.6);
            first.channel = "sheet";
            verify(first.resolved === theme.resolveMotionProfile("sheet"));
            compare(JSON.stringify(first.resolved), JSON.stringify(Motion.resolve(theme, "sheet")));
            verify(first.resolved !== second.resolved);
            const legacy = style(legacyTheme, "controls");
            compare(JSON.stringify(legacy.resolved), JSON.stringify(Motion.resolve(legacyTheme, "controls")));
        }

        function test_clock_and_signature_are_shared_per_profile_and_follow_duration_changes() {
            const theme = config();
            const first = style(theme, "controls");
            const second = style(theme, "controls");
            const ambient = style(theme, "island");
            verify(first.times === second.times);
            verify(first.times !== ambient.times);
            verify(ambient.times === style(theme, "mascot").times);
            const original = first.times;
            const signature = first.signature;
            theme.animationScale = 0.5;
            verify(first.times !== original);
            verify(first.times === second.times);
            verify(first.signature !== signature);
            compare(first.signature, JSON.stringify([first.resolved, first.times]));
            compare(first.duration("press"), theme.duration(first.resolved.durations.press));
            const legacy = style(legacyTheme, "controls");
            compare(legacy.duration("release"), 60);
            legacyTheme.motionEnabled = false;
            compare(legacy.duration("release"), 0);
        }

        function test_collision_plan_reflects_and_stays_inside_wall() {
            const options = {motionOverrides: {gestureCollision: 0.7, gestureSpringModel: "mechanical",
                gestureDampingRatio: 0.2, springFrequency: 1.5}};
            const recipe = Motion.resolve(options, "sheet");
            const plan = Motion.boundedKineticPlan(recipe, 40, 0, -1000, 400, "settle", 0, 50);
            verify(plan.collisions > 0);
            compare(Motion.samplePlan(plan, 0), 40);
            compare(Motion.samplePlan(plan, 400), 0);
            compare(Motion.samplePlanVelocity(plan, 400), 0);
            for (let i = 0; i <= 400; i++) {
                const x = Motion.samplePlan(plan, i);
                verify(x >= -1e-7 && x <= 50.0000001);
                verify(Number.isFinite(Motion.samplePlanVelocity(plan, i)));
            }
            const exit = Motion.boundedKineticPlan(recipe, 40, 0, -1000, 400, "exit", 0, 50);
            compare(exit, Motion.kineticPlan(recipe, 40, 0, -1000, 400, "exit"));
            options.motionOverrides.gestureCollision = 0;
            const normal = Motion.resolve(options, "sheet");
            compare(Motion.boundedKineticPlan(normal, 40, 0, -1000, 400, "settle", 0, 50),
                Motion.kineticPlan(normal, 40, 0, -1000, 400, "settle"));
        }
        function test_pinch_pose_composes_scale_and_bounds_all_axes() {
            const a = Motion.pinchPose([0, 0, 0, 0], 1.2, 20, 15, -10, 1, 1, 1, 30, 30);
            fuzzyCompare(Math.exp(a[2]), 1.2, 1e-8);
            compare(a[3], 20);
            compare(a[0], 15);
            compare(a[1], -10);
            compare(Motion.pinchPose(a, 1, 0, 0, 0, 1, 1, 1, 30, 30), a);
            const b = Motion.pinchPose(a, 2, 100, 100, -100, 1, 1, 1, 30, 30);
            fuzzyCompare(Math.exp(b[2]), 1.45, 1e-8);
            compare(b[3], 32);
            compare(b[0], 30);
            compare(b[1], -30);
            compare(Motion.pinchPose([0,0,0,0], 2, 100, 100, -100, 0,0,0, 30,30), [0,0,0,0]);
        }
        function test_widget_reflow_offset_is_bounded_to_new_extent() {
            compare(Motion.reflowOffset(100, 0, 80, 300, 1), 100);
            compare(Motion.reflowOffset(500, 20, 80, 100, 1), 0);
            compare(Motion.reflowOffset(-100, 20, 80, 200, 1), -20);
            compare(Motion.reflowOffset(100, 0, 80, 300, 0), 0);
            const options = {motionOverrides: {widgetReflow: 1}};
            compare(Motion.resolve(options, "ambient").widgetReflow, 1);
            compare(Motion.resolve(options, "sheet").widgetReflow, 0);
            options.motionOverrides.motionQuality = "economy";
            compare(Motion.resolve(options, "ambient").widgetReflow, 0);
        }
        function test_parallax_and_economy_keep_input_policy() {
            for (const x of [-10000, -88, 0, 88, 10000])
                for (const v of [-4000, 0, 4000]) {
                    const lag = Motion.layerLag(x, v, 1, true, 6);
                    verify(Math.abs(lag) <= 6);
                    compare(lag, -Motion.layerLag(-x, -v, 1, true, 6));
                    compare(Motion.layerLag(x, v, 1, false, 6), 0);
                }
            compare(Motion.layerLag(0, 0, 1, true, 6), 0);
            const options = {motionOverrides: {motionQuality: "economy", gestureParallax: 1, gestureElevation: 1,
                pressRipple: 1, gestureVelocityDeformation: 1, gestureDistanceSensitivity: 1.5}};
            const sheet = Motion.resolve(options, "sheet");
            verify(sheet.spatial && sheet.fade && sheet.economy);
            compare(sheet.gestureDistanceSensitivity, 1.5);
            compare(sheet.gestureParallax, 0);
            compare(sheet.gestureElevation, 0);
            compare(sheet.gestureVelocityDeformation, 0);
            compare(Motion.resolve(options, "controls").pressRipple, 0);
            compare(Motion.resolve(options, "ambient").ambient, false);
            compare(Motion.resolve(options, "ambient").ambientAmplitude, 0);
            options.motionOverrides.motionQuality = "auto";
            compare(Motion.resolve(options, "sheet").gestureParallax, 1);
        }
        function test_soft_boundaries_preserve_regrab_and_directional_velocity() {
            for (const softness of [0, 0.5, 1]) {
                for (const anchor of [-28, -26, 0, 26, 28]) {
                    const at = Motion.boundedDragResponse(0, 22, 0.4, anchor, -28, 28, softness);
                    compare(at.offset, anchor);
                    for (let x = -80; x <= 80; ++x) {
                        const pose = Motion.boundedDragResponse(x, 22, 0.4, anchor, -28, 28, softness);
                        verify(pose.offset >= -28 && pose.offset <= 28 && pose.gain >= 0 && pose.gain <= 1);
                    }
                }
            }
            const hard = Motion.boundedDragResponse(0, 30, 0, 28, -28, 28, 0);
            compare(Motion.boundaryVelocity(hard, 100), 0);
            compare(Motion.boundaryVelocity(hard, -100), -100);
            const soft = Motion.boundedDragResponse(0, 30, 0, 28, -28, 28, 1);
            compare(Motion.boundaryVelocity(soft, -100), 0);
            const a = Motion.boundedDragResponse(2, 30, 0, 20, -28, 28, 1);
            const b = Motion.boundedDragResponse(2.001, 30, 0, 20, -28, 28, 1);
            fuzzyCompare((b.offset - a.offset) / 0.001, a.gain, 0.001);
        }
        function test_keyframes_interpolate_exact_positions_and_continuous_tangents() {
            const handles = [0.2, -0.2, 0.8, 1.2];
            const curve = Motion.keyframeCurve(handles);
            compare(curve.length, 18);
            compare(curve[4], 0.2);
            compare(curve[5], -0.2);
            compare(curve[10], 0.8);
            compare(curve[11], 1.2);
            compare(curve[16], 1);
            compare(curve[17], 1);
            for (const i of [0, 6]) {
                const left = (curve[i + 5] - curve[i + 3]) / (curve[i + 4] - curve[i + 2]);
                const right = (curve[i + 7] - curve[i + 5]) / (curve[i + 6] - curve[i + 4]);
                fuzzyCompare(left, right, 1e-8);
            }
            const settings = {motionOverrides: {curve: "keyframes", keyframeTime1: 0.2, keyframeValue1: -0.2,
                keyframeTime2: 0.8, keyframeValue2: 1.2}};
            const resolved = Motion.resolve(settings, "sheet");
            compare(resolved.curves.enter.points, curve);
            verify(resolved.curves.exit.type !== "keyframes");
            compare(Motion.importRecipe(Motion.exportRecipe(settings, "keyframes")).motionOverrides.keyframeValue2, 1.2);
        }
        function test_multi_key_timeline_interpolates_and_bounds_free_count() {
            for (let count = 1; count <= 6; count++) {
                let handles = [];
                for (let i=0; i<count; i++) handles.push((i+1)/(count+1), i%2 ? 1.2 : -0.2);
                handles = Motion.canonicalTimeline(handles);
                const curve = Motion.timelineCurve(handles);
                compare(curve.length, (count+1)*6);
                for (let i=0; i<count; i++) {
                    compare(curve[i*6+4], handles[2*i]);
                    compare(curve[i*6+5], handles[2*i+1]);
                    const time = handles[2*i];
                    verify(Math.abs(Motion.splineSlope(curve,time-1e-6)-Motion.splineSlope(curve,time+1e-6)) < 0.002);
                }
                compare(curve[curve.length-1], 1);
                const added = Motion.addTimelineKey(handles);
                compare(added.points.length, Math.min(6,count+1)*2);
            }
            const bad = Motion.canonicalTimeline([0.95,0.2,0.1,2,0.01,-4,0.2,0.8,0.3,1,0.4,1]);
            for (let i=2;i<bad.length;i+=2) verify(bad[i]-bad[i-2]>=0.039999);
            compare(bad[3],1.3);
            compare(bad[5],-0.3);
            const theme = {motionOverrides:{curve:"timeline",timelineCount:5,timelineTime1:0.9,timelineTime2:0.1}};
            const normalized = Motion.normalizeOverrides(theme.motionOverrides);
            const roundTrip = Motion.importRecipe(Motion.exportRecipe(theme,"timeline"));
            compare(roundTrip.motionOverrides,normalized);
            const r = Motion.resolve(theme,"sheet");
            compare(r.curves.enter.points.length,36);
            verify(r.curves.exit.type !== "timeline");
            verify(Motion.resolve(Object.assign({},theme,{reducedMotion:true}),"sheet").curves.enter.type !== "timeline");
        }
        function test_opacity_monotone_and_rotation_preview_only() {
            const theme=config({speed:0.5,motionOverrides:{curve:"timeline",timelineEntryRotation:8,
                timelineRotationMode:"independent",timelineRotationValue1:-0.3,
                timelineOpacityMode:"independent",timelineOpacityValue1:0.8,timelineOpacityValue2:0.2,
                transitionMomentum:1,dockFactor:2}});
            const s=style(theme,"dock");
            const opacity=Motion.timelineTrackHandles(theme,"opacity");
            verify(opacity[1]<=opacity[3] && opacity[3]<=opacity[5]);
            compare(theme.motionValue("timelineOpacityValue2"),opacity[3]);
            theme.setMotionOption("timelineOpacityValue2",0.1);
            settle(theme);
            compare(theme.motionValue("timelineOpacityValue2"),opacity[3]);
            compare(s.fadeCurve(true),Motion.timelineCurve(opacity));
            compare(s.fadeCurve(false),s.bezierCurve("fade"));
            const ordinary=createTemporaryObject(transitionFactory,root,{style:s,shown:false});
            const lab=createTemporaryObject(transitionFactory,root,{style:s,shown:false,entryRotation:8});
            ordinary.shown=true; lab.shown=true;
            compare(ordinary.poseRotation,0);
            tryVerify(()=>lab.ordinaryPhase>0.01 && lab.ordinaryPhase<0.9,1000);
            verify(Math.abs(lab.poseRotation)>0 && Math.abs(lab.poseRotation)<=12);
            const before=lab.poseRotation;
            lab.shown=false;
            compare(lab.poseRotation,before);
            tryCompare(lab,"running",false,2500);
            compare(lab.poseRotation,0);
            theme.setOption("reducedMotion",true);
            settle(theme);
            compare(s.resolved.timelineEntryRotation,0);
            compare(s.fadeCurve(true),s.bezierCurve("fade"));
        }
        function test_local_contact_recipe_matches_sheet_without_spatial_resolution() {
            const settings={reducedMotion:true,motionOverrides:{sheetPairSensitivity:1.5,sheetThreeSensitivity:0.75,
                sheetCornerSensitivity:1.25,sheetPinchInAction:"close",sheetThreeRightAction:"apps",sheetCornerAction:"windows"}};
            const local=Motion.localContactRecipe(settings);
            const sheet=Motion.resolve(settings,"sheet");
            for(const key of Object.keys(local)) compare(local[key],sheet[key],key);
            compare(Object.keys(local).length,8);
            verify(!Object.prototype.hasOwnProperty.call(local,"curves"));
        }
        function test_precision_key_edits_keep_other_handles_and_constraints() {
            const p=[0.2,0.2,0.5,0.6,0.8,0.9];
            const q=Motion.nudgeTimelineKey(p,2,"master",true,0.01,-0.01);
            compare(q,[0.2,0.2,0.51,0.59,0.8,0.9]);
            compare(p,[0.2,0.2,0.5,0.6,0.8,0.9]);
            compare(Motion.nudgeTimelineKey(p,2,"x",false,0.01,0),p);
            fuzzyCompare(Motion.nudgeTimelineKey([0.22,0.2875],0,"x",false,0,0.01)[1],0.2975,0.000001);
            const bounded=Motion.nudgeTimelineKey([0.2,0.5,0.24,0.5],0,"opacity",true,0.05,0.05);
            fuzzyCompare(bounded[0],0.2,0.000001);
            compare(bounded[1],0.5);
            compare(Motion.nudgeTimelineKey(p,1,"master",true,0.01,0),null);
            compare(Motion.nudgeTimelineKey(p,0,"master",true,NaN,0),null);
        }
        function test_detached_timeline_times_counts_and_relink() {
            let settings={motionOverrides:{curve:"timeline"}};
            const master=Motion.timelineHandles(settings);
            settings.motionOverrides=Motion.timelineEdit(settings,master,"x");
            const linked=Motion.timelineTrackHandles(settings,"x");
            settings.motionOverrides=Motion.timelineRetiming(settings,"x",true);
            verify(Motion.timelineDetached(settings,"x"));
            compare(Motion.timelineTrackHandles(settings,"x"),linked);
            const custom=[0.12,0.4,0.32,1.2,0.65,0.8,0.9,1.05];
            settings.motionOverrides=Motion.timelineEdit(settings,custom,"x");
            compare(Motion.timelineTrackHandles(settings,"x"),custom);
            compare(Motion.timelineHandles(settings),master);
            const added=Motion.addTimelineKey(master);
            settings.motionOverrides=Motion.timelineEdit(settings,added.points,"master","insert",added.index/2);
            compare(Motion.timelineTrackHandles(settings,"x"),custom);
            const before=Motion.timelineCurve(custom);
            settings.motionOverrides=Motion.timelineRetiming(settings,"x",false);
            verify(!Motion.timelineDetached(settings,"x"));
            const relink=Motion.timelineTrackHandles(settings,"x");
            for(let i=0;i<relink.length;i+=2){
                compare(relink[i],added.points[i]);
                fuzzyCompare(relink[i+1],Motion.timelineSample(before,relink[i]),0.000001);
            }
            compare(Motion.importRecipe(Motion.exportRecipe(settings,"tracks")).motionOverrides,settings.motionOverrides);
        }
        function test_independent_timeline_tracks_share_keys_and_keep_role_isolation() {
            let settings = {motionOverrides:{curve:"timeline"}};
            const base = Motion.timelineHandles(settings);
            let x = base.slice();
            x[1] = -0.2; x[3] = 1.2;
            settings.motionOverrides = Motion.timelineEdit(settings,x,"x");
            compare(Motion.timelineTrackHandles(settings,"x"),x);
            compare(Motion.timelineTrackHandles(settings,"y"),base);
            let r = Motion.resolve(settings,"dock");
            compare(r.transitionTracks.x,Motion.timelineCurve(x));
            compare(r.transitionTracks.y,undefined);
            compare(Motion.resolve(settings,"notifications").transitionTracks,{});
            compare(Motion.resolve(Object.assign({},settings,{reducedMotion:true}),"sheet").transitionTracks,{});
            const added = Motion.addTimelineKey(base);
            settings.motionOverrides = Motion.timelineEdit(settings,added.points,"master","insert",added.index/2);
            let expanded = Motion.timelineTrackHandles(settings,"x");
            compare(expanded.length,8);
            expanded.splice(added.index,2);
            compare(expanded,x);
            settings.motionOverrides = Motion.timelineEdit(settings,base,"master","remove",added.index/2);
            compare(Motion.timelineTrackHandles(settings,"x"),x);
            compare(Motion.importRecipe(Motion.exportRecipe(settings,"tracks")).motionOverrides,settings.motionOverrides);
            const theme = config({speed:0.5,motionOverrides:Object.assign({},settings.motionOverrides,
                {entryStyle:"slide",exitStyle:"sink",transitionMomentum:1,dockFactor:2})});
            const style = createTemporaryObject(styleFactory,root,{theme:theme,channel:"dock"});
            const pose = createTemporaryObject(transitionFactory,root,{style:style,shown:false});
            compare(style.transitionCurve("exit","x"),style.bezierCurve("exit"));
            pose.shown=true;
            tryVerify(()=>pose.ordinaryPhase>0.02 && pose.ordinaryPhase<0.9,1000);
            compare(pose.ordinaryCurves[1],Motion.timelineCurve(x));
            const expected=(pose.ordinaryTo[1]-pose.ordinaryFrom[1])*Motion.splineSlope(pose.ordinaryCurves[1],pose.ordinaryPhase)*1000/pose.ordinaryDuration;
            fuzzyCompare(pose.ordinaryVelocities()[1],expected,0.000001);
            const before=[pose.reveal,pose.poseX,pose.poseY,pose.poseScale];
            pose.shown=false;
            compare([pose.reveal,pose.poseX,pose.poseY,pose.poseScale],before);
            verify(pose.kineticActive);
            tryCompare(pose,"running",false,2500);
        }
        function test_custom_bezier_is_monotone_in_time_and_respects_roles() {
            const settings = {motionOverrides: {curve: "custom", curveX1: 0.9, curveX2: 0.1, curveY1: -0.3, curveY2: 1.3}};
            const points = Motion.customBezier(settings);
            compare(points[0], 0.1);
            compare(points[2], 0.9);
            let previous = 0;
            for (let i = 0; i <= 100; ++i) {
                const p = Motion.bezierPoint(points, i / 100);
                verify(p.x >= previous && p.y >= -0.3 && p.y <= 1.3);
                previous = p.x;
            }
            const r = Motion.resolve(settings, "sheet");
            compare(r.curves.enter.points, points);
            compare(r.curves.release.points, points);
            compare(r.curves.settle.points, points);
            verify(r.curves.exit.type !== "custom" && r.curves.fade.type !== "custom" && r.curves.press.type !== "custom");
            settings.reducedMotion = true;
            verify(Motion.resolve(settings, "sheet").curves.enter.type !== "custom");
            compare(Motion.importRecipe(Motion.exportRecipe(settings, "curve")).motionOverrides.curve, "custom");
        }
        function test_recipe_exchange_strict_and_private() {
            const settings = {motionBase: "apple", motionDessert: "mochi", speed: 1.5,
                motionStrength: 1.1, motionDistance: 20, reducedMotion: true,
                motionOverrides: {gestureVelocityDeformation: 0.8, gestureSpringModel: "mechanical"}};
            const exported = Motion.exportRecipe(settings, "공유 조합");
            const imported = Motion.importRecipe(exported);
            compare(imported.name, "공유 조합");
            compare(imported.motionBase, "apple");
            compare(imported.motionOverrides.gestureVelocityDeformation, 0.8);
            verify(!exported.includes("reducedMotion"));
            const invalid = JSON.parse(exported);
            invalid.recipe.motionOverrides.gestureMass = 999;
            function rejected(input) {
                try { Motion.importRecipe(input); }
                catch (_) { return true; }
                return false;
            }
            verify(rejected(JSON.stringify(invalid)));
            invalid.recipe.motionOverrides = {unknown: 1};
            verify(rejected(JSON.stringify(invalid)));
            invalid.recipe.motionOverrides = {};
            invalid.recipe.reducedMotion = true;
            verify(rejected(JSON.stringify(invalid)));
            verify(rejected(" ".repeat(17000)));
            compare(Motion.changedControls(settings).length, 4);
        }
        function test_island_axes_and_bounded_pose_velocity() {
            compare(Motion.boundedPoseVelocity(0, -20, 0, 100), 0);
            compare(Motion.boundedPoseVelocity(0, 20, 0, 100), 20);
            compare(Motion.boundedPoseVelocity(100, 20, 0, 100), 0);
            compare(Motion.boundedPoseVelocity(50, -20, 0, 100), -20);
            const options = {motionOverrides: {islandMorphMomentum: 1, islandContentBlend: 0.8, gestureHorizontalSpring: 0}};
            compare(Motion.resolve(options, "ambient").islandMorphMomentum, 1);
            compare(Motion.resolve(options, "sheet").islandMorphMomentum, 0);
            compare(Motion.resolve(options, "ambient").islandContentBlend, 0.8);
            compare(Motion.axisRecipe(Motion.resolve(options, "ambient"), "x").gestureSpring, 0);
        }
        function test_velocity_deformation_is_area_preserving_and_bounded() {
            for (const distance of [-500, -88, 0, 88, 500])
                for (const speed of [-4000, -650, 0, 650, 4000]) {
                    const shape = Motion.gestureShape(distance, 88, 1, true, speed, 1);
                    verify(shape.along >= 1 && shape.along <= 1.1);
                    fuzzyCompare(shape.along * shape.cross, 1, 1e-9);
                    compare(shape.along, Motion.gestureShape(-distance, 88, 1, true, -speed, 1).along);
                }
            compare(Motion.gestureShape(0, 88, 0, true, 0, 1).along, 1);
            verify(Motion.gestureShape(0, 88, 0, true, 650, 1).along > 1);
            compare(Motion.gestureShape(88, 88, 1, false, 650, 1).along, 1);
            compare(Motion.gestureShape(88, 88, 1, true, 650, 0).along, Motion.gestureShape(88, 88, 1, true).along);
        }
        function test_tiny_axis_retains_exact_initial_pose_on_shared_clock() {
            const theme = config();
            const motion = style(theme, "dock");
            const plans = motion.coupledGesturePlans([0.4, 20, 0, 0.99995],
                [1, 0, 0, 1], [0, 0, 0, 0], "enter", 0, true);
            compare(plans[3].duration, plans[0].duration);
            compare(Motion.samplePlan(plans[3], 0), 0.99995);
            compare(Motion.samplePlan(plans[3], plans[3].duration), 1);
            const tiny = motion.coupledGesturePlans([1, 0, 0, 0.99995],
                [1, 0, 0, 1], [0, 0, 0, 0], "enter", 0, true);
            verify(tiny[3].duration > 0);
            compare(Motion.samplePlan(tiny[3], 0), 0.99995);
        }
        function test_glass_lens_geometry_and_texture_budget() {
            compare(Motion.glassLensGeometry(40,20,100,60,1,1),[40,20,100,60]);
            compare(Motion.glassLensGeometry(40,20,100,60,1.2,0.8),[30,26,120,48]);
            compare(Motion.glassTextureSize(320,160),[320,160]);
            compare(Motion.glassTextureSize(4096,2048),[512,256]);
            compare(Motion.glassTextureSize(300,1200),[64,256]);
            compare(Motion.glassRefractionDistance(1,true),18);
            compare(Motion.glassRefractionDistance(100,true),18);
            compare(Motion.glassRefractionDistance(1,false),0);
            compare(Motion.glassRefractionDistance(NaN,true),0);
            compare(Motion.resolve({motionOverrides:{glassRefraction:1}},"sheet").glassRefraction,1);
            compare(Motion.resolve({motionOverrides:{glassRefraction:1},reducedMotion:true},"sheet").glassRefraction,0);
            compare(Motion.resolve({motionOverrides:{glassRefraction:1,motionQuality:"economy"}},"sheet").glassRefraction,0);
        }
        function test_surface_gpu_budget_accounts_for_dpr_and_scale() {
            compare(Motion.surfaceGpuBudget(1000,1000,1,1),true);
            compare(Motion.surfaceGpuBudget(1000,1000,1,1.04),false);
            compare(Motion.surfaceGpuBudget(500,500,2,1),true);
            compare(Motion.surfaceGpuBudget(500,500,2,1.04),false);
            compare(Motion.surfaceGpuBudget(320,240,1.25,1.04),true);
            compare(Motion.surfaceGpuBudget(320,240,NaN,1),false);
            compare(Motion.surfaceGpuBudget(320,240,0,1),false);
            compare(Motion.surfaceGpuBudget(100,100,12,1),false);
            compare(Motion.surfaceGlassAllowed(400,400,2,1,true,1.04),true);
            compare(Motion.surfaceGlassAllowed(400,400,2,1,false,1.04),false);
            compare(Motion.surfaceGlassAllowed(400,400,2,0,true,1.04),false);
        }
        function test_surface_trail_vector_and_rotation_hull_bounds() {
            compare(Motion.motionBlurVector(0,0,1,true,30),[0,0]);
            fuzzyCompare(Math.hypot(...Motion.motionBlurVector(10000,10000,1,true,30)),24,0.000001);
            compare(Motion.motionBlurVector(1000,1000,1,false,30),[0,0]);
            const v=Motion.motionBlurVector(10000,-10000,1,true,14);
            fuzzyCompare(Math.hypot(v[0],v[1]),12,0.000001);
            verify(v[0]>0 && v[1]<0);
            const r=Motion.resolve({motionOverrides:{surfaceMotionBlur:1,gestureSpring:2,damping:0}},"dock");
            compare(r.surfaceMotionBlur,1);
            compare(Motion.resolve({motionOverrides:{surfaceMotionBlur:1}},"controls").surfaceMotionBlur,0);
            compare(Motion.resolve({motionOverrides:{surfaceMotionBlur:1},reducedMotion:true},"dock").surfaceMotionBlur,0);
            for(const from of [-10.4,-8,8,10.4]) for(const velocity of [-10000,0,10000]){
                const plan=Motion.limitKineticPlan(Motion.kineticPlan(r,from,0,velocity,400,"enter"),-12,12,1);
                const trace=Motion.planTrace(plan);
                verify(trace.min>=-12.000001 && trace.max<=12.000001);
                compare(Motion.samplePlan(plan,0),from);
                compare(Motion.samplePlan(plan,400),0);
            }
        }
        function test_motion_blur_distance_is_bounded_symmetric_and_accessible() {
            compare(Motion.motionBlurDistance(39, 1, true), 0);
            compare(Motion.motionBlurDistance(1000, 0, true), 0);
            compare(Motion.motionBlurDistance(1000, 1, false), 0);
            compare(Motion.motionBlurDistance(Infinity, 1, true), 0);
            for (const strength of [0, 0.25, 0.5, 1]) {
                let previous = 0;
                for (let speed = 0; speed <= 5000; speed += 25) {
                    const d = Motion.motionBlurDistance(speed, strength, true);
                    verify(d >= previous && d <= 24 * strength);
                    fuzzyCompare(Motion.motionBlurDistance(-speed, strength, true), -d, 0.000001);
                    previous = d;
                }
            }
            const overrides = {motionBlur: 1};
            compare(Motion.resolve({motionOverrides: overrides}, "sheet").motionBlur, 1);
            compare(Motion.resolve({motionOverrides: overrides, reducedMotion: true}, "sheet").motionBlur, 0);
            compare(Motion.resolve({motionOverrides: {motionBlur:1,motionQuality:"economy"}}, "sheet").motionBlur, 0);
        }
        function test_pinch_spring_preserves_bounds_and_axis_independence() {
            const r = Motion.resolve({motionOverrides: {pinchRebound: 1, gestureRotationSpring: 0,
                gestureHorizontalSpring: 2, gestureSpring: 2, damping: 0, curve: "spring"}}, "dock");
            compare(Motion.axisRecipe(r, "rotation").gestureSpring, 0);
            compare(Motion.axisRecipe(r, "x").gestureSpring, r.gestureSpring * 2);
            const spin = Motion.pinchReturnPlan(r, "rotation", 20, 400, -32, 32);
            const pan = Motion.pinchReturnPlan(r, "x", 20, 400, -36, 36);
            let previous = 20;
            for (let i = 0; i <= 100; i++) {
                const time = 4 * i;
                const angle = Motion.samplePlan(spin, time);
                verify(angle >= -0.000001 && angle <= previous + 0.000001);
                previous = angle;
                verify(Math.abs(Motion.samplePlan(pan, time)) <= 36.000001);
            }
            compare(Motion.samplePlan(pan, 0), 20);
            compare(Motion.samplePlan(pan, 400), 0);
            compare(Motion.samplePlanVelocity(pan, 400), 0);
            const old = Motion.resolve({}, "dock");
            compare(Motion.pinchReturnPlan(old, "rotation", 20, 400, -32, 32),
                Motion.kineticPlan(old, 20, 0, 0, 400, "exit"));
            for (const start of [Math.log(0.65), -0.1, 0.1, Math.log(1.45)]) {
                const plan = Motion.pinchReturnPlan(r, "scale", start, 400, Math.log(0.65), Math.log(1.45));
                const trace = Motion.planTrace(plan);
                verify(trace.min >= Math.log(0.65) - 0.000001);
                verify(trace.max <= Math.log(1.45) + 0.000001);
            }
        }
        function test_dock_swipe_action_is_whitelisted_and_channel_scoped() {
            const r = Motion.resolve({motionOverrides: {dockSwipeUpAction: "windows", dockSwipeDownAction: "controls"}}, "dock");
            compare(Motion.dockSwipeAction(r, -1), "windows");
            compare(Motion.dockSwipeAction(r, 1), "controls");
            compare(Motion.dockSwipeAction(r, 0), "none");
            const invalid = Motion.resolve({motionOverrides: {dockSwipeUpAction: "command", dockSwipeDownAction: "bad"}}, "dock");
            compare(Motion.dockSwipeAction(invalid, -1), "apps");
            compare(Motion.dockSwipeAction(invalid, 1), "dismiss");
            compare(Motion.resolve({motionOverrides: {dockSwipeUpAction: "windows"}}, "sheet").dockSwipeUpAction, "auto");
        }
        function test_nonlinear_damping_and_axis_recipes() {
            const linear = Motion.mechanicalCurve(2, 1, 1, 1, 0.3, 1, 0);
            compare(linear, Motion.mechanicalCurve(2, 1, 1, 1, 0.3, 1));
            const nonlinear = Motion.mechanicalCurve(2, 1, 1, 1, 0.3, 1, 1);
            verify(JSON.stringify(linear) !== JSON.stringify(nonlinear));
            let peakLinear = 0, peakNonlinear = 0;
            for (let i = 0; i <= 240; i++) {
                const t = i / 240;
                peakLinear = Math.max(peakLinear, Motion.sampleKinetic(linear, t) - 1);
                peakNonlinear = Math.max(peakNonlinear, Motion.sampleKinetic(nonlinear, t) - 1);
            }
            verify(peakNonlinear < peakLinear);
            compare(Motion.sampleKinetic(nonlinear, 0), 0);
            compare(Motion.sampleKinetic(nonlinear, 1), 1);
            const theme = config({motionOverrides: {gestureHorizontalSpring: 0, gestureVerticalSpring: 2,
                gestureScaleSpring: 0, gestureNonlinearDamping: 0.5, gestureSpringModel: "mechanical"}});
            const motion = style(theme, "dock");
            const plans = motion.coupledGesturePlans([0, 40, 40, 0.9], [1, 0, 0, 1], [0, 0, 0, 0], "enter", 0);
            compare(plans[1].duration, plans[2].duration);
            for (const plan of [plans[1], plans[3]]) {
                let previous = plan.from;
                for (let i = 1; i <= 48; ++i) {
                    const sample = Motion.samplePlan(plan, plan.duration * i / 48);
                    verify(plan.from > plan.to ? sample <= previous + 1e-6 : sample >= previous - 1e-6);
                    previous = sample;
                }
            }
            compare(Motion.axisRecipe(motion.resolved, "x").gestureSpring, 0);
            compare(Motion.axisRecipe(motion.resolved, "y").gestureSpring, motion.resolved.gestureSpring * 2);
            compare(Motion.resolve(theme, "notifications").gestureHorizontalSpring, 1);
        }
        function test_coupled_pose_has_one_settlement_time() {
            const theme = config({motionOverrides: {gestureVelocityTiming: 1, gestureExitFactor: 1.4}});
            const motion = style(theme, "dock");
            const plans = motion.coupledGesturePlans([0.4, 20, -40, 0.96], [1, 0, 0, 1],
                [2, -50, 10, 0.02], "enter", 0);
            verify(plans[0].duration > 0);
            for (const plan of plans) {
                compare(plan.duration, plans[0].duration);
                compare(Motion.samplePlan(plan, plan.duration), plan.to);
                compare(Motion.samplePlanVelocity(plan, plan.duration), 0);
            }
            const staticAxis = motion.coupledGesturePlans([0.4, 20, 0, 1], [1, 0, 0, 1],
                [2, -50, 0, 0], "enter", 0);
            compare(staticAxis[2].duration, 0);
            compare(staticAxis[3].duration, 0);
            compare(staticAxis[0].duration, staticAxis[1].duration);
            const fallback = motion.coupledGesturePlans([1, 20, 0, 1], [1, 0, 0, 1],
                [0, -2000, 0, 0], "enter", 0);
            compare(fallback[0].duration, 0);
            verify(fallback[1].duration > 0);
            compare(fallback[1].duration, motion.gestureTime(20, 0, -2000, "enter"));
            verify(fallback[1].duration < motion.gestureTime(20, 0, 0, "enter"));
        }
        function test_channel_gesture_tuning_isolated_and_round_trips() {
            const theme = config({motionOverrides: {gestureSpring: 1.2, gestureResistance: 0.6}});
            const dock = style(theme, "dock");
            const sheet = style(theme, "sheet");
            const toast = style(theme, "notifications");
            const launcher = style(theme, "launcher");
            const before = [dock.signature, sheet.signature, launcher.signature];
            const toastBefore = toast.signature;
            verify(theme.setMotionOption("notificationsGestureSpring", 0));
            verify(theme.setMotionOption("notificationsGestureResistance", 2));
            settle(theme);
            compare([dock.signature, sheet.signature, launcher.signature], before);
            verify(toast.signature !== toastBefore);
            compare(toast.resolved.gestureSpring, 0);
            compare(toast.resolved.gestureResistance, 1.2);
            compare(dock.resolved.gestureSpring, 1.2);
            const recipe = Motion.recipe(theme, "Channels");
            compare(recipe.motionOverrides.notificationsGestureSpring, 0);
            compare(recipe.motionOverrides.notificationsGestureResistance, 2);
            compare(Motion.resolve(recipe, "notifications").gestureSpring, 0);
            compare(Motion.resolve(recipe, "sheet").gestureResistance, 0.6);
        }
        function test_anchored_resistance_retains_pose_and_local_gain() {
            for (const resistance of [0, 0.4, 1, 2]) {
                for (const raw of [-300, -150, -88, -40, 0, 40, 88, 150, 300]) {
                    const before = Motion.dragResponse(raw, 88, resistance);
                    for (const step of [-20, -1, 0, 1, 20]) {
                        const after = Motion.anchoredDragResponse(step, 88, resistance, before.offset);
                        const uninterrupted = Motion.dragResponse(raw + step, 88, resistance);
                        fuzzyCompare(after.offset, uninterrupted.offset, 0.0001);
                        fuzzyCompare(after.gain, uninterrupted.gain, 0.0001);
                    }
                }
            }
            for (const anchor of [-500, 500]) {
                const held = Motion.anchoredDragResponse(0, 88, 2, anchor);
                compare(held.offset, anchor);
                const moved = Motion.anchoredDragResponse(anchor > 0 ? -5 : 5, 88, 2, anchor);
                verify(Number.isFinite(moved.offset) && Math.abs(moved.offset) < Math.abs(anchor));
            }
        }

        function test_velocity_duration_is_bounded_and_independent_of_exit_factor() {
            const resolved = Motion.resolve({motionOverrides: {gestureVelocityTiming: 1, gestureExitFactor: 1.5}}, "sheet");
            compare(Motion.gestureDuration(resolved, 60, 0, 0, 300, "settle"), 300);
            compare(Motion.gestureDuration(resolved, 60, 0, 900, 300, "settle"), 300);
            const fast = Motion.gestureDuration(resolved, 60, 0, -4000, 300, "settle");
            verify(fast >= 165 && fast < 240);
            const extreme = Motion.gestureDuration(resolved, 60, 0, -Number.MAX_VALUE, 300, "settle");
            verify(Number.isFinite(extreme) && extreme >= 165 && extreme <= 300);
            compare(Motion.gestureDuration(resolved, 60, 0, 0, 300, "exit"), 450);
            const fixed = Motion.resolve({motionOverrides: {gestureVelocityTiming: 0}}, "sheet");
            compare(Motion.gestureDuration(fixed, 60, 0, -4000, 300, "settle"), 300);
            const fadeOnly = style(config({fades: false, motionOverrides: {entryStyle: "fade", exitStyle: "fade"}}), "sheet");
            verify(fadeOnly.duration("exit") > 0, "legacy fade style retains spatial motion even without fades");
            verify(fadeOnly.gesturePlan(20, 240, 500, "exit").duration > 0);
        }
        function test_shared_element_geometry_has_exact_bounded_endpoints() {
            const source = {x: 10, y: 20, width: 80, height: 32};
            const target = {x: 300, y: 20, width: 500, height: 650};
            verify(Motion.validSharedRect(source, 1000, 800));
            verify(!Motion.validSharedRect({x: -2, y: 0, width: 10, height: 10}, 1000, 800));
            verify(!Motion.validSharedRect({x: 0, y: 0, width: 0, height: 10}, 1000, 800));
            const a = Motion.sharedElementPose(source, target, 16, 32, 0, 1);
            compare(a.x, source.x);
            compare(a.width, source.width);
            compare(a.radius, 16);
            compare(a.contentOpacity, 0);
            const b = Motion.sharedElementPose(source, target, 16, 32, 1, 1);
            compare(b.x, target.x);
            compare(b.height, target.height);
            compare(b.contentOpacity, 1);
            let previous = 0;
            for (let i = 0; i <= 100; ++i) {
                const pose = Motion.sharedElementPose(source, target, 16, 32, i / 100, 1);
                verify(pose.width >= source.width && pose.width <= target.width);
                verify(pose.contentOpacity >= previous);
                fuzzyCompare(pose.contentOpacity + pose.shellOpacity, 1, 0.0001);
                previous = pose.contentOpacity;
            }
            compare(Motion.sharedElementPose(source, target, 16, 32, 0, 0).contentOpacity, 1);
        }
        function test_frame_statistics_are_bounded_and_use_nearest_rank() {
            const report = Motion.frameStats([1, 2, 3, 4, 50, NaN, -1, 0], 120);
            compare(report.count, 5);
            compare(report.p50, 3);
            compare(report.p95, 50);
            compare(report.p99, 50);
            compare(report.max, 50);
            compare(report.mean, 12);
            compare(report.overBudget, 1);
            fuzzyCompare(report.budget, 1000 / 120, 0.0001);
            compare(Motion.frameStats(Array(300).fill(10), 60).count, 240);
            compare(Motion.frameStats([], 60).count, 0);
        }
        function test_frame_distribution_and_export_are_bounded_and_private() {
            const samples = [8,9,18,30,90,8,20,20,NaN,0];
            const stats = Motion.frameStats(samples, 120);
            compare(stats.count, 8);
            compare(stats.bands, [2,1,4,1]);
            compare(stats.overBudget, 6);
            compare(stats.longestLateRun, 4);
            fuzzyCompare(stats.overBudgetRatio, 0.75, 0.000001);
            const json = JSON.parse(Motion.frameReportJSON(samples, 120, {
                channel:"dock", source:"drag", scenario:"exit", playbackRate:1,
                timestamp:1234, name:"private", coordinates:[10,20]}));
            compare(json.version, 1);
            compare(json.targetHz, 120);
            compare(json.context, {channel:"dock", source:"drag", scenario:"exit", playbackRate:1});
            compare(json.intervals.length, 8);
            const display={width:1280,height:800,dpr:1.25,renderer:"opengl",serial:"private"};
            const extended=JSON.parse(Motion.frameReportJSON(samples,120,{display:display,source:"drag",
                captureTargetHz:60,quality:"economy",inputDevice:"touch"}));
            compare(extended.context.display,{width:1280,height:800,dpr:1.25,orientation:"landscape",renderer:"opengl"});
            compare(extended.context.captureTargetHz,60);
            compare(extended.targetHz,120);
            compare(extended.context.inputDevice,"touch");
            verify(!JSON.stringify(extended).includes("private"));
            compare(Motion.frameDisplayContext(0,800,1,"opengl"),null);
            verify(!JSON.stringify(json).includes("private"));
            verify(!JSON.stringify(json).includes("coordinates"));
            compare(Motion.frameReportJSON([],60,{}), "");
            const limited = JSON.parse(Motion.frameReportJSON(Array(400).fill(8), 60, {}));
            compare(limited.intervals.length, 240);
        }
        function test_randomized_drag_and_kinetic_stress() {
            // Reproducible PRNG: cover interleaved directions and different
            // settings without a flaky test seed.
            let seed = 7331;
            function next() {
                seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
                return seed / 4294967296;
            }
            for (let n = 0; n < 400; ++n) {
                const r = Motion.resolve({motionOverrides: {
                    gestureSpringModel: n % 2 ? "mechanical" : "auto",
                    gestureSpring: next() * 2, gestureResistance: next() * 2,
                    gestureMass: 0.5 + next() * 1.5, gestureStiffness: 0.5 + next() * 1.5,
                    gestureDampingRatio: 0.1 + next() * 1.5,
                    springFrequency: 0.5 + next() * 1.5,
                    gestureDistanceTiming: next(), gestureVelocityTiming: next()
                }}, "sheet");
                const detent = 30 + next() * 120;
                const a = (next() - 0.5) * 1000;
                const b = (next() - 0.5) * 400;
                const first = Motion.dragResponse(a, detent, r.gestureResistance);
                const anchor = Motion.anchoredDragResponse(0, detent, r.gestureResistance, first.offset);
                fuzzyCompare(anchor.offset, first.offset, 0.00001);
                const second = Motion.anchoredDragResponse(b, detent, r.gestureResistance, first.offset);
                verify(Number.isFinite(second.offset) && second.gain >= 0 && second.gain <= 1);
                const velocity = (next() - 0.5) * 8000 * second.gain;
                const duration = Motion.gestureDuration(r, second.offset, 0, velocity, 300, "settle");
                const plan = Motion.kineticPlan(r, second.offset, 0, velocity, duration, "settle");
                compare(Motion.samplePlan(plan, plan.duration), 0);
                compare(Motion.samplePlanVelocity(plan, plan.duration), 0);
                for (let i = 0; i <= 16; ++i) {
                    const t = plan.duration * i / 16;
                    verify(Number.isFinite(Motion.samplePlan(plan, t)));
                    verify(Number.isFinite(Motion.samplePlanVelocity(plan, t)));
                    verify(Number.isFinite(Motion.samplePlanAcceleration(plan, t)));
                }
            }
        }
        function test_ripple_and_elevation_respect_bounds_and_channel() {
            for (const width of [12, 48, 180]) {
                for (const height of [12, 48, 72]) {
                    for (const x of [0, 0.25, 0.5, 0.75, 1]) {
                        for (const y of [0, 0.5, 1]) {
                            for (const phase of [0, 0.25, 0.5, 1]) {
                                const r = Motion.rippleGeometry(width, height, 16, x, y, phase, 1);
                                verify(r.radius >= 0 && r.x - r.radius >= -0.0001 && r.x + r.radius <= width + 0.0001);
                                verify(r.y - r.radius >= -0.0001 && r.y + r.radius <= height + 0.0001);
                                verify(r.opacity >= 0 && r.opacity <= 0.34);
                            }
                        }
                    }
                }
            }
            compare(Motion.gestureShadowDepth(0, 88, 1, true), 1);
            compare(Motion.gestureShadowDepth(88, 88, 1, true), 1.35);
            compare(Motion.gestureShadowDepth(1000, 88, 1, false), 1);
            const options = {motionOverrides: {pressRipple: 1, gestureElevation: 1}};
            compare(Motion.resolve(options, "controls").pressRipple, 1);
            compare(Motion.resolve(options, "dock").pressRipple, 0);
            compare(Motion.resolve(options, "controls").gestureElevation, 0);
            compare(Motion.resolve(options, "sheet").gestureElevation, 1);
        }
        function test_predictive_preview_pose_is_bounded_and_isolated() {
            for (const strength of [0, 0.2, 0.8, 1]) {
                for (let x = -100; x <= 400; x += 2) {
                    const pose = Motion.backPreviewPose(x, 88, strength);
                    verify(pose.opacity >= 0 && pose.opacity <= 1);
                    verify(pose.scale >= 0.965 && pose.scale <= 1);
                    verify(pose.shift >= -24 && pose.shift <= 0);
                }
            }
            compare(Motion.backPreviewPose(88, 88, 1).opacity, 1);
            compare(Motion.backPreviewPose(88, 88, 0).opacity, 0);
            const config = {motionOverrides: {sheetBackPreview: 0.4}};
            compare(Motion.resolve(config, "sheet").sheetBackPreview, 0.4);
            compare(Motion.resolve(config, "dock").sheetBackPreview, 0);
        }
        function test_mechanical_spring_regimes_and_shape() {
            for (const mass of [0.5, 1, 2]) {
                for (const stiffness of [0.5, 1, 2]) {
                    for (const zeta of [0.1, 0.65, 0.99999, 1, 1.00001, 1.6]) {
                        const points = Motion.mechanicalCurve(0, 1, mass, stiffness, zeta, 1);
                        compare(points.length, 144);
                        compare(Motion.sampleKinetic(points, 0), 0);
                        compare(Motion.sampleKinetic(points, 1), 1);
                        for (const n of points) verify(Number.isFinite(n));
                    }
                }
            }
            const low = Motion.mechanicalCurve(0, 1, 1, 1, 0.2, 1);
            const critical = Motion.mechanicalCurve(0, 1, 1, 1, 1, 1);
            verify(Motion.sampleKinetic(low, 0.4) > 1);
            verify(Motion.sampleKinetic(critical, 0.4) < 1);
            const theme = config({motionOverrides: {gestureSpringModel: "mechanical", gestureMass: 1.5, gestureStiffness: 1.8, gestureDampingRatio: 1.2, gestureDeformation: 1}});
            const motion = style(theme, "sheet");
            compare(motion.resolved.gestureSpringModel, "mechanical");
            compare(Motion.recipe(theme, "Mechanical").motionOverrides.gestureMass, 1.5);
            const shape = motion.gestureShape(100, 88);
            verify(shape.along > 1 && shape.cross < 1);
            fuzzyCompare(shape.along * shape.cross, 1, 0.0001);
            theme.setOption("reducedMotion", true);
            settle(theme);
            compare(motion.gestureShape(100, 88).along, 1);
            compare(motion.gestureShape(100, 88).cross, 1);
        }
        function test_ordinary_spline_velocity_matches_time_domain_derivative() {
            const cubic = [1 / 3, 1, 2 / 3, 1, 1, 1];
            for (let i = 1; i < 100; ++i) {
                const p = i / 100;
                fuzzyCompare(Motion.splineSlope(cubic, p), 3 * Math.pow(1 - p, 2), 0.00001);
            }
            const custom = [0.1, 0.7, 0.8, 1.2, 1, 1];
            for (let i = 1; i < 100; ++i) {
                const t = i / 100, h = 0.000001;
                const left = Motion.bezierPoint(custom, t - h);
                const right = Motion.bezierPoint(custom, t + h);
                const point = Motion.bezierPoint(custom, t);
                fuzzyCompare(Motion.splineSlope(custom, point.x), (right.y - left.y) / (right.x - left.x), 0.0001);
            }
            const keys = Motion.keyframeCurve([0.2, 0.3, 0.8, 1.1]);
            verify(Math.abs(Motion.splineSlope(keys, 0.2 - 0.000001) - Motion.splineSlope(keys, 0.2 + 0.000001)) < 0.001);
            compare(Motion.splineSlope(cubic, 1), 0);
            verify(Math.abs(Motion.splineSlope([0, 1, 0, 1, 1, 1], 0)) <= 32);
        }

        function test_retarget_does_not_retire_the_presented_surface_data() {
            return [{tag:"ordinary", momentum:0},{tag:"kinetic", momentum:1}];
        }
        function test_retarget_does_not_retire_the_presented_surface(data) {
            const theme = config({speed:0.5, motionOverrides:{dockFactor:2, entryStyle:"slide",
                exitStyle:"sink", transitionMomentum:data.momentum}});
            const motion = style(theme,"dock");
            const pose = createTemporaryObject(transitionFactory,root,{style:motion,shown:false});
            pose.shown = true;
            tryVerify(() => pose.reveal > 0.01 && pose.reveal < 0.9,1000);
            let retired = 0;
            const published = [];
            pose.runningChanged.connect(() => {
                if (!pose.running) {
                    ++retired;
                    published.push([pose.reveal,pose.poseY,pose.shown]);
                }
            });
            pose.shown = false;
            compare(retired,0,"a clock handoff must not hide the native presentation");
            verify(pose.running);
            tryCompare(pose,"running",false,2500);
            compare(retired,1);
            compare(published[0][0],0);
            compare(published[0][1],pose.exitY);
            compare(published[0][2],false);
            pose.shown = true;
            tryVerify(() => pose.reveal > 0.01 && pose.reveal < 0.9,1000);
            pose.shown = false;
            pose.settle();
            compare(retired,2);
            compare(published[1],[0,pose.exitY,false]);
        }
        function test_ordinary_dock_retarget_inherits_momentum_by_default() {
            const theme = config({speed: 0.5, motionOverrides: {dockFactor: 2, entryStyle: "slide",
                exitStyle: "sink", curve: "spring", damping: 0}});
            const motion = style(theme, "dock");
            const other = style(theme, "sheet");
            const pose = createTemporaryObject(transitionFactory, root, {style: motion, shown: true});
            verify(pose !== null);
            compare(motion.resolved.transitionMomentum, 1);
            compare(other.resolved.transitionMomentum, 1);
            compare(Motion.resolve(theme, "notifications").transitionMomentum, 0);
            pose.settle();
            pose.shown = false;
            tryVerify(() => pose.ordinaryPhase > 0.01 && pose.ordinaryPhase < 0.9, 1000);
            verify(pose.ordinaryVelocities()[2] > 0);
            const before = [pose.reveal, pose.poseX, pose.poseY, pose.poseScale];
            pose.shown = true;
            compare([pose.reveal, pose.poseX, pose.poseY, pose.poseScale], before);
            verify(pose.kineticActive, "an ordinary close/open can hand its outgoing velocity to the spring");
            theme.setOption("reducedMotion", true);
            settle(theme);
            compare(pose.running, false);
            compare([pose.reveal, pose.poseX, pose.poseY, pose.poseScale], [1, 0, 0, 1]);
            theme.setOption("reducedMotion", false);
            settle(theme);
            theme.setMotionOption("transitionMomentum", 0);
            settle(theme);
            pose.shown = false;
            wait(40);
            verify(pose.running);
            pose.shown = true;
            compare(pose.kineticActive, false, "explicit legacy zero preserves the existing ordinary curve");
            tryCompare(pose, "running", false, 2500);
            compare(pose.reveal, 1);
        }

        function test_hidden_tracking_is_quarantined_until_a_fresh_contact() {
            const theme = config({motionOverrides: {entryStyle: "slide", exitStyle: "sink"}});
            const motion = style(theme, "dock");
            const pose = createTemporaryObject(transitionFactory, root,
                {style: motion, shown: false, measurePaintVelocity: true});
            pose.trackProgress = 0.4;
            pose.tracking = true;
            verify(pose.trackingActive);
            verify(pose.reveal > 0);
            pose.trackVelocity = 2;
            pose.presentationActive = false;
            verify(pose.trackingSuppressed);
            verify(!pose.running);
            compare(pose.reveal, 0);
            compare(pose.poseX, pose.exitX);
            compare(pose.paintVelocity, [0,0]);
            pose.trackProgress = 0.9;
            compare(pose.reveal, 0);
            pose.presentationActive = true;
            pose.trackProgress = 0.7;
            compare(pose.reveal, 0);
            pose.shown = true;
            compare(pose.reveal, 1);
            pose.tracking = false;
            verify(!pose.releasePending);
            verify(!pose.running);
            wait(50);
            compare(pose.reveal, 1);
            pose.shown = false;
            pose.settle();
            pose.trackProgress = 0.5;
            pose.tracking = true;
            verify(pose.trackingActive);
            fuzzyCompare(pose.reveal, 0.5, 0.001);
        }

        function test_kinetic_target_change_keeps_current_pose_and_settles() {
            const theme = config({speed: 0.5, motionOverrides: {dockFactor: 2, entryStyle: "slide", exitStyle: "sink"}});
            const motion = style(theme, "dock");
            const pose = createTemporaryObject(transitionFactory, root, {style: motion, shown: false});
            pose.trackProgress = 0.3;
            pose.tracking = true;
            pose.trackVelocity = 1.5;
            pose.tracking = false;
            pose.shown = true;
            tryCompare(pose, "kineticActive", true);
            wait(40);
            const before = [pose.reveal, pose.poseX, pose.poseY, pose.poseScale];
            pose.shown = false;
            compare([pose.reveal, pose.poseX, pose.poseY, pose.poseScale], before);
            verify(pose.kineticActive);
            wait(40);
            const reversed = [pose.reveal, pose.poseX, pose.poseY, pose.poseScale];
            pose.shown = true;
            compare([pose.reveal, pose.poseX, pose.poseY, pose.poseScale], reversed);
            tryCompare(pose, "running", false, 2500);
            compare(pose.reveal, 1);
            compare(pose.poseX, 0);
            compare(pose.poseY, 0);
            compare(pose.poseScale, 1);
        }
        function test_distance_timing_and_analytic_acceleration() {
            const r = Motion.resolve({motionOverrides: {gestureDistanceTiming: 1, gestureVelocityTiming: 0}}, "sheet");
            compare(Motion.gestureDuration(r, 88, 0, 0, 300, "settle"), 300);
            compare(Motion.gestureDuration(r, 8, 0, 0, 300, "settle"), 180);
            compare(Motion.gestureDuration(r, 880, 0, 0, 300, "settle"), 480);
            compare(Motion.gestureDuration(r, 0, 1, 0, 300, "enter", 1), 300);
            const plan = Motion.kineticPlan(r, 88, 0, -400, 300, "settle");
            const trace = Motion.planTrace(plan);
            compare(trace.accelerations.length, 97);
            compare(Motion.samplePlanAcceleration(plan, 300), 0);
            verify(trace.maxAccelerationJump >= 0);
            for (let t = 0.5; t < 299; t += 3) {
                // Skip segment joins, where the cubic acceleration is one-sided.
                if (Math.abs(t / 12.5 - Math.round(t / 12.5)) < 0.001) continue;
                const finite = (Motion.samplePlanVelocity(plan, t + 0.001) - Motion.samplePlanVelocity(plan, t - 0.001)) * 500000;
                const acceleration = Motion.samplePlanAcceleration(plan, t);
                fuzzyCompare(acceleration, finite, 0.1);
                verify(acceleration >= trace.minAcceleration - 0.0001 && acceleration <= trace.maxAcceleration + 0.0001);
            }
        }
        function test_kinetic_driver_playback_rate_changes_clock_not_model() {
            const driver = createTemporaryObject(kineticFactory, root);
            const plan = Motion.kineticPlan(Motion.resolve({}, "sheet"), 40, 0, 0, 200, "settle");
            driver.start([plan], 0.25);
            compare(driver.milliseconds, 200);
            compare(driver.playbackMilliseconds, 800);
            driver.stop();
            driver.start([plan], 2);
            compare(driver.milliseconds, 200);
            compare(driver.playbackMilliseconds, 100);
            tryCompare(driver, "running", false, 500);
        }
        function test_analytic_trace_bounds_dense_samples() {
            for (const velocity of [-4000, -600, 0, 300, 4000]) {
                const r = Motion.resolve({motionOverrides: {gestureSpring: 2, damping: 0, springFrequency: 2}}, "sheet");
                const plan = Motion.kineticPlan(r, 60, 0, velocity, 300, "settle");
                const trace = Motion.planTrace(plan);
                compare(trace.velocities.length, 97);
                verify(trace.peakTime >= 0 && trace.peakTime <= 300);
                fuzzyCompare(Math.abs(Motion.samplePlanVelocity(plan, trace.peakTime)), trace.peakSpeed, 0.001);
                for (let i = 0; i <= 1200; i++) {
                    const time = i / 4;
                    const value = Motion.samplePlan(plan, time);
                    const speed = Motion.samplePlanVelocity(plan, time);
                    verify(value >= trace.min - 0.00001 && value <= trace.max + 0.00001);
                    verify(Math.abs(speed) <= trace.peakSpeed + 0.00001);
                }
            }
        }
        function test_trace_matches_curve_derivative_and_samples() {
            const resolved = Motion.resolve({}, "sheet");
            const plan = Motion.kineticPlan(resolved, 60, 0, -400, 300, "settle");
            const trace = Motion.planTrace(plan);
            compare(trace.values.length, 97);
            compare(trace.values[0], 60);
            compare(trace.values[96], 0);
            compare(trace.duration, 300);
            verify(trace.peakSpeed >= Math.abs(trace.initialVelocity));
            compare(Motion.samplePlanVelocity(plan, 300), 0);
            for (let time = 1; time < 300; time += 3) {
                const numerical = (Motion.samplePlan(plan, time + 0.001) - Motion.samplePlan(plan, time - 0.001)) / 0.002 * 1000;
                fuzzyCompare(Motion.samplePlanVelocity(plan, time), numerical, 0.01);
            }
            const nearZero = Motion.kineticCurve(-1.5, 0.000001, 0.35, 1);
            const zero = Motion.kineticCurve(-1.5, 0, 0.35, 1);
            for (let i = 0; i <= 100; i++)
                fuzzyCompare(Motion.sampleKinetic(nearZero, i / 100), Motion.sampleKinetic(zero, i / 100), 0.0001);
        }
        function test_regrabbing_a_transition_preserves_current_pose() {
            const theme = config({speed: 0.5, motionOverrides: {dockFactor: 2, entryStyle: "slide", exitStyle: "sink"}});
            const motion = style(theme, "dock");
            const pose = createTemporaryObject(transitionFactory, root, {style: motion, shown: true});
            verify(pose !== null);
            pose.settle();
            pose.shown = false;
            wait(70);
            verify(pose.running && pose.poseY > 0);
            const before = [pose.poseX, pose.poseY, pose.poseScale, pose.fadeAmount, pose.reveal];
            pose.trackProgress = 0;
            pose.tracking = true;
            compare([pose.poseX, pose.poseY, pose.poseScale, pose.fadeAmount, pose.reveal], before);
            pose.trackProgress = 0.5;
            fuzzyCompare(pose.poseY, before[1] * 0.5, 0.0001);
            pose.tracking = false;
            verify(pose.running, "the pending release must keep the surface alive");
            pose.shown = true;
            tryCompare(pose, "releasePending", false);
            tryCompare(pose, "running", false, 2500);
            compare(pose.poseY, 0);
            compare(pose.poseScale, 1);
            compare(pose.reveal, 1);
        }
        function test_driver_does_not_restart_after_synchronous_stop() {
            const driver = createTemporaryObject(kineticFactory, root);
            const plan = Motion.kineticPlan(Motion.resolve({}, "sheet"), 40, 0, 0, 200, "settle");
            let calls = 0;
            driver.sampled.connect(() => { calls++; driver.stop(); });
            driver.start([plan]);
            compare(calls, 1);
            compare(driver.running, false);
            wait(80);
            compare(calls, 1);
        }

        function test_drag_resistance_is_symmetric_continuous_and_preserves_velocity() {
            for (const resistance of [0, 0.4, 1, 2]) {
                const detent = 88;
                compare(Motion.dragResponse(40, detent, resistance).offset, 40);
                compare(Motion.dragResponse(detent, detent, resistance).gain, 1);
                let previous = 0;
                for (let distance = 0; distance <= 800; distance += 2) {
                    const response = Motion.dragResponse(distance, detent, resistance);
                    verify(response.offset >= previous && response.offset <= distance + 0.0001);
                    compare(Motion.dragResponse(-distance, detent, resistance).offset, -response.offset);
                    const numerical = (Motion.dragResponse(distance + 0.001, detent, resistance).offset - response.offset) / 0.001;
                    fuzzyCompare(numerical, response.gain, 0.001);
                    previous = response.offset;
                }
            }
        }
        function test_kinetic_driver_restarts_from_current_position_and_stops() {
            const driver = createTemporaryObject(kineticFactory, root);
            verify(driver !== null);
            const resolved = Motion.resolve({}, "sheet");
            let values = [];
            driver.sampled.connect(sample => { values = sample; });
            const first = Motion.kineticPlan(resolved, 90, 0, -400, 300, "settle");
            driver.start([first]);
            compare(values[0], 90);
            wait(70);
            verify(driver.running && Math.abs(values[0] - 90) > 1);
            const held = values[0];
            driver.stop();
            wait(80);
            compare(values[0], held);
            driver.start([Motion.kineticPlan(resolved, held, 0, 160, 200, "settle")]);
            compare(values[0], held);
            tryCompare(driver, "running", false, 1000);
            compare(values[0], 0);
            driver.start([Motion.kineticPlan(resolved, 10, 0, 0, 0, "settle")]);
            compare(values[0], 0);
            compare(driver.running, false);
        }
        function test_kinetic_driver_terminal_sample_is_unique() {
            const driver = createTemporaryObject(kineticFactory, root);
            const plan = Motion.kineticPlan(Motion.resolve({}, "sheet"), 10, 0, 0, 120, "exit");
            let terminals = 0;
            driver.sampled.connect(values => { if (values[0] === 0) ++terminals; });
            driver.start([plan]);
            tryCompare(driver, "running", false, 1000);
            compare(terminals, 1);
            compare(driver.plans.length, 0);
        }
        function test_kinetic_driver_restart_from_running_observer() {
            const driver = createTemporaryObject(kineticFactory, root);
            const recipe = Motion.resolve({}, "sheet");
            const first = Motion.kineticPlan(recipe, 10, 0, 0, 120, "exit");
            const next = Motion.kineticPlan(recipe, 30, 20, 0, 240, "exit");
            let restart = false;
            let values = [];
            driver.sampled.connect(sample => { values = sample; });
            driver.runningChanged.connect(() => {
                if (restart && !driver.running) {
                    restart = false;
                    driver.start([next]);
                }
            });
            driver.start([first]);
            restart = true;
            driver.stop();
            verify(driver.running);
            compare(driver.milliseconds, 240);
            compare(values[0], 30);
            tryCompare(driver, "running", false, 1000);
            compare(values[0], 20);
            driver.start([first]);
            restart = true;
            tryVerify(() => !restart, 1000);
            verify(driver.running);
            compare(driver.milliseconds, 240);
            tryCompare(driver, "running", false, 1000);
            compare(values[0], 20);
        }
        function test_kinetic_driver_running_observer_can_cancel_initial_start() {
            const driver = createTemporaryObject(kineticFactory, root);
            const recipe = Motion.resolve({}, "sheet");
            const plan = Motion.kineticPlan(recipe, 10, 0, 0, 120, "exit");
            const observed = [];
            driver.runningChanged.connect(() => {
                observed.push(driver.running);
                if (driver.running) driver.stop();
            });
            driver.start([plan]);
            compare(observed, [true, false]);
            verify(!driver.running);
            compare(driver.plans.length, 0);
            compare(driver.milliseconds, 0);
        }
        function test_kinetic_driver_terminal_sample_can_start_latest_plan() {
            const driver = createTemporaryObject(kineticFactory, root);
            const recipe = Motion.resolve({}, "sheet");
            const first = Motion.kineticPlan(recipe, 10, 0, 0, 120, "exit");
            const next = Motion.kineticPlan(recipe, 30, 20, 0, 240, "exit");
            let replaced = false;
            let values = [];
            driver.sampled.connect(sample => {
                values = sample;
                if (!replaced && sample[0] === 0) {
                    replaced = true;
                    driver.start([next]);
                }
            });
            driver.start([first]);
            tryVerify(() => replaced, 1000);
            verify(driver.running);
            compare(driver.milliseconds, 240);
            tryCompare(driver, "running", false, 1000);
            compare(values[0], 20);
        }
        function test_kinetic_sample_exact_endpoints_and_no_overshooting_exit() {
            const resolved = Motion.resolve({}, "notifications");
            for (const velocity of [-4000, -600, 0, 600, 4000]) {
                const plan = Motion.kineticPlan(resolved, 20, 320, velocity, 250, "exit");
                compare(Motion.samplePlan(plan, 0), 20);
                compare(Motion.samplePlan(plan, 250), 320);
                let previous = 20;
                for (let ms = 1; ms <= 250; ++ms) {
                    const value = Motion.samplePlan(plan, ms);
                    verify(value >= previous - 0.0001 && value <= 320);
                    previous = value;
                }
            }
        }

        function test_default_kinetic_rebound_peak() {
            const recipe = Motion.resolve({}, "sheet");
            const plan = Motion.kineticPlan(recipe, 0, 1, 0, 300, "enter");
            let peak = 0;
            for (let ms = 0; ms <= 300; ++ms)
                peak = Math.max(peak, Motion.samplePlan(plan, ms) - 1);
            verify(peak >= 0.10 && peak <= 0.14, "marshmallow overshoot = " + peak);
        }
        function test_kinetic_curve_endpoints_tangent_and_bounds() {
            for (const damping of [0, 0.35, 1]) {
                for (const frequency of [0.5, 1, 2]) {
                    for (const slope of [-1.5, 0, 3, 5]) {
                        const curve = Motion.kineticCurve(slope, 3, damping, frequency);
                        compare(curve.length, 144);
                        fuzzyCompare(curve[1] / curve[0], slope, 0.0001);
                        compare(curve[142], 1);
                        compare(curve[143], 1);
                        compare(curve[141], 1);
                        let previous = 0;
                        for (let i = 0; i < curve.length; i += 2) {
                            verify(Number.isFinite(curve[i + 1]));
                            verify(curve[i] > previous && curve[i] <= 1);
                            verify(curve[i + 1] > -0.3 && curve[i + 1] < 1.7);
                            previous = curve[i];
                        }
                    }
                }
            }
        }
        function test_gesture_momentum_and_monotone_exit() {
            const settings = {motionOverrides: {gestureMomentum: 1}};
            const resolved = Motion.resolve(settings, "sheet");
            const forward = Motion.gestureCurve(resolved, 60, 0, -600, 200, "settle");
            const reverse = Motion.gestureCurve(resolved, 60, 0, 300, 200, "settle");
            verify(forward[1] > 0 && reverse[1] < 0);
            const exit = Motion.gestureCurve(resolved, 60, 300, 1800, 200, "exit");
            compare(exit.length, 6);
            verify(exit[1] >= 0 && exit[1] <= 1);
            const disabled = Motion.resolve({motionOverrides: {gestureMomentum: 0}}, "sheet");
            fuzzyCompare(Motion.gestureCurve(disabled, 60, 0, -600, 200, "settle")[1], 0, 0.0001);
        }
        function test_kinetic_recipe_round_trip_and_accessibility() {
            const theme = config({motionOverrides: {curve: "physics", gestureMomentum: 1.8,
                gestureSpring: 1.5, springFrequency: 1.7, gestureSettleFactor: 0.8}});
            const motion = style(theme, "sheet");
            compare(motion.bezierCurve("enter").length, 144);
            compare(motion.resolved.gestureMomentum, 1.8);
            const copy = Motion.recipe(theme, "Kinetic");
            compare(copy.motionOverrides.springFrequency, 1.7);
            compare(copy.motionOverrides.gestureSettleFactor, 0.8);
            theme.setOption("reducedMotion", true);
            settle(theme);
            verify(!motion.spatial);
            compare(motion.bezierCurve("enter").length, 6);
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
            verify(motion.entryScale < 1, "structural scale has a minimum even when press stretch is zero");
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

        function test_hig_structural_recipe_geometry_and_accessibility() {
            for (const channel of Motion.channels) {
                for (const entry of ["rise", "slide", "zoom", "fade"]) {
                    for (const exit of ["sink", "slide", "shrink", "fade"]) {
                        const settings = {motionDistance: 12, motionStrength: 1,
                            motionOverrides: {entryStyle: entry, exitStyle: exit, stretch: 0}};
                        const normal = Motion.resolve(settings, channel);
                        verify(normal.entryScale < 1 && normal.exitScale < 1);
                        verify(Math.abs(normal.entryX) + Math.abs(normal.entryY) > 0);
                        verify(Math.abs(normal.exitX) + Math.abs(normal.exitY) > 0);
                        const reduced = Motion.resolve(Object.assign({}, settings, {reducedMotion: true}), channel);
                        compare([reduced.entryX, reduced.entryY, reduced.exitX, reduced.exitY], [0, 0, 0, 0]);
                        compare([reduced.entryScale, reduced.exitScale], [1, 1]);
                        const still = Motion.resolve(Object.assign({}, settings, {motionDistance: 0}), channel);
                        compare(still.spatial, false);
                        compare(still.fade, false);
                        const disabled = Motion.resolve(Object.assign({}, settings, {animationsEnabled: false}), channel);
                        compare(disabled.spatial, false);
                        compare(disabled.fade, false);
                    }
                }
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
            verify(motion.entryY > 0, "zoom still has a short spatial path");
            verify(motion.entryScale < 1);
            theme.setMotionOption("exitStyle", "shrink");
            settle(theme);
            compare(motion.exitX, 0);
            verify(motion.exitY > 0, "shrink still has a short spatial path");
            verify(motion.exitScale < 1);
            theme.setMotionOption("entryStyle", "fade");
            settle(theme);
            theme.setMotionOption("speed", 0.5);
            settle(theme);
            theme.setMotionOption("launcherFactor", 2);
            settle(theme);
            verify(motion.entryScale < 1);
            compare(motion.entryX, 0);
            verify(motion.entryY > 0);
            verify(motion.duration("enter") > 0);
            theme.setOption("fades", false);
            settle(theme);
            verify(motion.duration("enter") > 0, "minimal spatial style does not depend on fading");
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
            compare(motion.duration("enter"), 0, "zero geometry is immediate, not dry-fade");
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
