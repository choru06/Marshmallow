// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/motion.js"), "utf8");
const motion = new Function(source.replace(/^\s*\.pragma library\s*$/m, "")
    + "\nreturn {resolve,channels,bases,desserts,islandOverlayHeight,frameReportJSON,pressResponsePose,controls,choices,definition,value};")();

test("indexed motion definitions preserve every numeric and choice default", () => {
    for (const control of motion.controls) {
        assert.equal(motion.definition(control.key), control);
        assert.equal(motion.value({}, control.key), control.defaultValue, control.key);
    }
    for (const choice of motion.choices) {
        assert.equal(motion.value({}, choice.key), "auto", choice.key);
        for (const option of choice.options)
            assert.equal(motion.value({motionOverrides: {[choice.key]: option.id}}, choice.key), option.id);
    }
    for (const key of ["__proto__", "constructor", "unknown", ["speed"], null]) {
        assert.equal(motion.definition(key), undefined);
        assert.equal(motion.value({}, key), undefined);
    }
});

test("HIG geometry and accessibility policy covers every shipped recipe and channel", () => {
    let count = 0;
    for (const base of motion.bases)
        for (const dessert of motion.desserts)
            for (const channel of motion.channels)
                for (const entryStyle of ["auto", "rise", "slide", "zoom", "fade"])
                    for (const exitStyle of ["auto", "sink", "slide", "shrink", "fade"]) {
                        const settings = {motionBase: base.id, motionDessert: dessert.id,
                            motionOverrides: {entryStyle, exitStyle, stretch: 0}};
                        const normal = motion.resolve(settings, channel);
                        const name = [base.id, dessert.id, channel, entryStyle, exitStyle].join("/");
                        assert.ok(normal.entryScale < 1 && normal.exitScale < 1, name);
                        assert.ok(Math.abs(normal.entryX) + Math.abs(normal.entryY) > 0, name);
                        assert.ok(Math.abs(normal.exitX) + Math.abs(normal.exitY) > 0, name);
                        for (const mode of [{reducedMotion: true}, {animationsEnabled: false},
                            {motionDistance: 0}, {motionStrength: 0}]) {
                            const still = motion.resolve({...settings, ...mode}, channel);
                            assert.equal(still.spatial, false, name);
                            assert.deepEqual([still.entryScale, still.exitScale], [1, 1], name);
                            assert.deepEqual([still.entryX, still.entryY, still.exitX, still.exitY], [0, 0, 0, 0], name);
                            if (!mode.reducedMotion) assert.equal(still.fade, false, name);
                        }
                        count++;
                    }
    assert.equal(count, motion.bases.length * motion.desserts.length * motion.channels.length * 25);
});

test("ordinary retarget and visible widget reflow default on, explicit legacy zero is preserved", () => {
    for (const [channel, key] of [["dock", "transitionMomentum"], ["sheet", "transitionMomentum"],
        ["ambient", "islandMorphMomentum"], ["ambient", "widgetReflow"]]) {
        assert.equal(motion.resolve({}, channel)[key], 1);
        assert.equal(motion.resolve({motionOverrides: {[key]: 0}}, channel)[key], 0);
    }
    assert.equal(motion.resolve({motionOverrides: {motionQuality: "economy"}}, "ambient").widgetReflow, 0);
});

test("island overlay budget is bounded by output and configured size", () => {
    assert.equal(motion.islandOverlayHeight(1080, 42, 22, 1), 640);
    assert.equal(motion.islandOverlayHeight(480, 42, 22, 1), 408);
    assert.equal(motion.islandOverlayHeight(2160, 42, 22, 1.14), Math.floor(640 * 1.14));
    assert.equal(motion.islandOverlayHeight(100, 50, 22, 1), 48);
});

test("actual island callback report keeps a distinct source and removes identifying context", () => {
    const report = JSON.parse(motion.frameReportJSON([16, 17, 18], 60, {
        channel: "island", source: "live", scenario: "morph",
        display: {width: 800, height: 600, dpr: 1, renderer: "software", serial: "private"},
        identifier: "private"
    }));
    assert.deepEqual([report.context.channel, report.context.source, report.context.scenario], ["island", "live", "morph"]);
    assert.equal(report.statistics.count, 3);
    assert.ok(!JSON.stringify(report).includes("private"));
});

test("shared press responses are bounded and zero motion has identity paint", () => {
    for (const mode of ["classic", "squish", "lift", "tilt"]) {
        const still = motion.pressResponsePose(mode, 0, 1, 1);
        assert.equal(still.scaleX, 1); assert.equal(still.scaleY, 1);
        assert.ok(still.rotation === 0 && still.lift === 0);
        for (const pressure of [-2, 0, 0.5, 1, 3]) {
            const p = motion.pressResponsePose(mode, 0.16, pressure, 1);
            assert.ok(p.scaleX >= 0.84 && p.scaleX <= 1.16);
            assert.ok(p.scaleY >= 0.84 && p.scaleY <= 1.16);
            assert.ok(Math.abs(p.rotation) <= 2.25 && Math.abs(p.lift) <= 4.35);
        }
    }
    const squash = motion.pressResponsePose("squish", 0.035, 1, 0);
    assert.ok(squash.scaleX > 1 && squash.scaleY < 1);
    assert.ok(motion.pressResponsePose("tilt", 0.035, 1, 0).rotation < 0);
});

/* Targeted integration guard, not a general QML parser or a substitute for
 * Qt Quick tests. Keep these previously audited consumers on shared policy. */
test("audited shell consumers cannot silently restore old HIG bypasses", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    for (const name of ["ScreenShell.qml", "DesktopWidgets.qml"]) {
        const content = qml(name);
        assert.doesNotMatch(content, /startupReveal\.enabled[^\n]*NumberAnimation/, name);
        assert.match(content, /startupReveal\.(barScale|widgetsScale)/, name);
    }
    assert.match(qml("StartupReveal.qml"), /readonly property MotionTransition widgetsPose:/);
    assert.doesNotMatch(qml("Surface.qml"), /#3d493239|pageSlide\.restart\(/i);
    assert.match(qml("Surface.qml"), /pageMotion\.replayContinuous\(\)/);
    assert.match(qml("Controls.qml"), /DisclosureMotion\s*\{\s*id: pose/);
    assert.match(qml("Controls.qml"), /ConfirmationMotion\s*\{\s*id: sessionExchange/);
    assert.match(qml("ToastCard.qml"), /onClicked: card\.requestClose\(\)/);
    assert.match(qml("TrayDrawer.qml"), /Templates\.DisclosureSection\s*\{/);
    assert.match(qml("AppearanceSettings.qml"), /visible: selected \|\| entry\.running/);
});

test("common layout templates never interpolate spatial reveal in reduced motion", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell/templates", name), "utf8");
    assert.match(qml("DisclosureSection.qml"), /readonly property real reveal: bodyPose\.progress/);
    assert.match(qml("InlineConfirmBar.qml"), /readonly property real reveal: exchange\.progress/);
    for (const [name, property] of [["ScreenPageTemplate.qml", "emptyReveal"]]) {
        const source = qml(name);
        assert.match(source, new RegExp("Behavior on " + property + " \\{\\s*enabled: [^\\n]*motion\\.spatial"), name);
    }
    const empty = qml("EmptyStateCard.qml");
    assert.match(empty, /property: "effectProgress"/);
    assert.match(empty, /easing\.bezierCurve: motion\.fadeCurve\(true\)/);
    assert.doesNotMatch(empty, /opacity:[^\n]*empty\.trailing\b/);
});

test("notification reading motion and session confirmation follow the spatial policy", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const toast = qml("ToastCard.qml");
    assert.match(toast, /id: bodyPose\s+style: notificationMotion/);
    assert.match(toast, /bodyPose\.replayContinuous\(\)/);
    assert.doesNotMatch(toast, /id: bodyRevealMotion/);
    const controls = qml("Controls.qml");
    assert.match(controls, /poseScale: pose\.paintScale/);
    assert.match(controls, /xScale: motion\.spatial \? 1 - sessionFooter\.confirmReveal/);
    assert.match(controls, /xScale: motion\.spatial \? 1 - \(1 - sessionFooter\.confirmReveal\)/);
});

test("tool tabs and media picker retain outgoing content on the shared motion engine", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const tools = qml("ToolsPanel.qml");
    assert.doesNotMatch(tools, /StackLayout\s*\{/);
    assert.match(tools, /component ToolPane: Item/);
    assert.match(tools, /visible: selected \|\| entry\.running/);
    assert.match(tools, /enabled: selected/);
    assert.match(tools, /shown: pane\.selected/);
    const media = qml("MediaCard.qml");
    assert.match(media, /id: pickerPose\s+objectName: "mediaPickerTransition"\s+style: pickerMotion/);
    assert.match(media, /pickerOpen \|\| \(pickerPose && pickerPose\.retained\)/);
    assert.match(media, /enabled: card\.pickerOpen && card\.canPick/);
    assert.match(media, /if \(!card\.pickerRetaining\) card\.syncPicker\(\)/);
});

test("launcher category and notification history transitions use the shared engine", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const launcher = qml("Launcher.qml");
    assert.match(launcher, /id: categoryPose\s+objectName: "launcherCategoryTransition"/);
    assert.match(launcher, /categoryPose\.replayContinuous\(\)/);
    assert.doesNotMatch(launcher, /id: category(?:Enter|X|Fade)\b/);
    const history = qml("Notifications.qml");
    assert.match(history, /id: searchPose\s+objectName: "notificationSearchTransition"/);
    assert.match(history, /id: emptyPose\s+objectName: "notificationEmptyTransition"/);
    assert.match(history, /visible: emptyPose\.shown \|\| emptyPose\.running/);
    assert.match(history, /id: searchSlot[\s\S]*?enabled: page\.searchOpen/);
});

test("lock error feedback and theme disclosures honor the shared motion policy", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const lock = qml("standalone/LockSurface.qml");
    assert.match(lock, /motionAllowed: feedbackMotion\.spatial/);
    assert.match(lock, /Shell\.MotionTransition\s*\{\s*id: errorPose/);
    assert.match(lock, /errorPose\.replayContinuous\(\)/);
    assert.doesNotMatch(lock, /id: shakeOffset|id: shake\b/);
    const studio = qml("ThemeStudio.qml");
    assert.match(studio, /scale: pose\.paintScale\s+opacity: pose\.paintOpacity/);
    assert.match(studio, /DisclosureMotion\s*\{\s*id: pose/);
});

test("launcher popup and explanatory disclosures use shared poses", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const launcher = qml("Launcher.qml");
    assert.match(launcher, /id: menuPose\s+objectName: "launcherMenuTransition"/);
    assert.match(launcher, /onAboutToHide: presentationOpen = false/);
    assert.match(launcher, /duration: Math\.max\(menuPose\.plannedDuration/);
    assert.doesNotMatch(launcher, /id: menuArrival/);
    const details = qml("InlineDetails.qml");
    assert.match(details, /shown: details\.open/);
    assert.match(details, /opacity: pose\.paintOpacity/);
    assert.match(details, /Accessible\.ignored: !details\.open/);
    assert.match(qml("AppLab.qml"), /component Details: InlineDetails/);
    assert.match(qml("AppLab.qml"), /editorPose\.replayContinuous\(\)/);
    assert.match(qml("RemotePanel.qml"), /component Details: InlineDetails/);
});

test("arrangement and remote status transitions preserve action contracts", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const pairing = qml("PairingPanel.qml");
    assert.match(pairing, /motionOverrides: theme\.motionOverrides/);
    assert.match(pairing, /onPresentationPhaseChanged:[^\n]*statusPose\.replayContinuous/);
    assert.match(pairing, /objectName: "pairActionSlot"\s+Layout\.fillWidth: true\s+Layout\.preferredHeight: 56/);
    const remote = qml("RemotePanel.qml");
    assert.match(remote, /onPresentationPhaseChanged:[^\n]*heroPose\.replayContinuous/);
    assert.match(remote, /id: shortcutPose[\s\S]*?shown: panel\.active/);
    assert.match(remote, /enabled: panel\.active\s+Accessible\.ignored: !panel\.active/);
});

test("all audited disclosures use the same bounded layout and retained pose controller", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const controller = qml("DisclosureMotion.qml");
    assert.match(controller, /MotionTransition\s*\{/);
    assert.match(controller, /!style\.spatial \|\| \(reserveOnOpen && shown\)/);
    assert.match(controller, /retained: shown \|\| running/);
    assert.match(controller, /Math\.max\(0, Math\.min\(1, reveal\)\)/);
    for (const [name, id] of [["InlineDetails.qml", "pose"], ["ThemeStudio.qml", "pose"],
        ["MediaCard.qml", "pickerPose"], ["Notifications.qml", "searchPose"],
        ["RemotePanel.qml", "shortcutPose"], ["templates/DisclosureSection.qml", "bodyPose"],
        ["Controls.qml", "pose"]]) {
        assert.match(qml(name), new RegExp("DisclosureMotion\\s*\\{\\s*id: " + id), name);
    }
    assert.match(qml("Notifications.qml"), /reserveOnOpen: true/);
    assert.match(qml("TrayDrawer.qml"), /retaining: expanded \|\| presentationActive/);
});

test("control disclosures settle offscreen and new widgets enter only after initial layout", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    assert.match(qml("MotionTransition.qml"), /if \(!style\.enabled \|\| !presentationActive\) \{ settle\(\); return; \}/);
    const controls = qml("Controls.qml");
    assert.match(controls, /presentationActive: controls\.visible/);
    assert.match(controls, /if \(pose\.running\) return;\s+if \(disclosure\.expanded\) scroller\.revealFocus\(\)/);
    const widgets = qml("WidgetBoard.qml");
    assert.match(widgets, /if \(layoutReady && canEnter\) card\.enter\(\)/);
    assert.match(widgets, /presentationActive: board\.canEnter && card\.place !== null/);
    assert.match(widgets, /y: card\.offsetY \+ card\.entryOffsetY/);
    assert.match(widgets, /Math\.max\(-y - offsetY, Math\.min/);
});

test("dock entries and window previews keep stable identity and share presentation motion", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const dock = qml("ScreenShell.qml");
    assert.match(dock, /id: bubblePose\s+objectName: "dockBubbleTransition"/);
    assert.doesNotMatch(dock, /Behavior on pop\s*\{/);
    assert.match(dock, /bubble\.height \* \(1 - bubble\.scale\) \+ bubble\.paintLift/);
    assert.match(dock, /id: iconArrival[\s\S]*?animateOnCompleted: dock\.pinnedReady && scene\.dockShown/);
    assert.match(dock, /ListSync\.syncKeyed\(pinnedRows, "appKey"/);
    assert.match(dock, /id: previewArrival[\s\S]*?presentationActive: dock\.bubbleShown && dock\.bubbleMenu/);
    assert.match(dock, /ListSync\.syncKeyed\(windowCardRows, "windowKey"/);
    assert.match(dock, /runningIndicator\.opacity = Qt\.binding\(\(\) => pinned\.row\.running !== "" \? 1 : pinned\.launchPending \? 0\.55 : 0\)/);
});

test("confirmation faces share finite complementary effects and dock order follows real keyed buttons", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const common = qml("ConfirmationMotion.qml");
    assert.match(common, /entryFade: 0\s+exitFade: 0/);
    assert.match(common, /effect: style\.fade \? Math\.max\(0, Math\.min\(1, fadeAmount\)\)/);
    assert.match(qml("templates/InlineConfirmBar.qml"), /enabled: bar\.confirming\s+Accessible\.ignored: !bar\.confirming/);
    assert.match(qml("Controls.qml"), /enabled: controls\.confirming\s+Accessible\.ignored: !controls\.confirming/);
    const dock = qml("ScreenShell.qml");
    assert.match(dock, /const poses = changed \? snapshotIconOrder\(\) : null/);
    assert.match(dock, /transform: Translate \{ x: pinned\.orderOffset \}/);
    assert.match(dock, /Motion\.boundedPoseVelocity\(delta, old\.velocity, lower, upper\)/);
    assert.match(dock, /onCanPresentIconOrderChanged: if \(!canPresentIconOrder\) settleIconOrder\(\)/);
    assert.match(dock, /if \(!canReorderIcons\) icon\.freezeOrder\(\);\s+else icon\.resumeOrder\(\)/);
});

test("tool geometry follows design tokens and hidden material invalidations defer paint", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    for (const name of ["ToolField.qml", "ToolChoice.qml"]) {
        const source = qml(name);
        assert.match(source, /implicitHeight: Design\.touchTarget \+ Design\.spacing\[0\]/);
        assert.match(source, /theme\.radius \?\? Design\.radius/);
        assert.doesNotMatch(source, /radius: 14/);
    }
    assert.match(qml("ToolResult.qml"), /theme\.surfaceRoundness \?\? theme\.radius \?\? Design\.radius/);
    const material = qml("MaterialDecoration.qml");
    assert.match(material, /if \(visible && available && paintTurn && !paintTurn\.running\) paintTurn\.start\(\)/);
    assert.match(material, /onEffectLayersChanged: invalidatePaint\(\)/);
    assert.match(material, /paintTurn\.stop\(\);\s+paintDirty = true/);
    assert.match(qml("ToolPage.qml"), /if \(!page\.visible \|\| !followFocus/);
});


test("authored geometry curves retain their exact points and independent role arrays", () => {
    const helpers = new Function(source.replace(/^\s*\.pragma library\s*$/m, "")
        + "\nreturn {customBezier,keyframeCurve,keyframeHandles,timelineCurve,timelineHandles};")();
    for (const curve of ["custom", "keyframes", "timeline"]) {
        const settings = {motionOverrides: {curve, curveX1: 0.7, curveX2: 0.1,
            curveY1: 1.2, keyframeTime1: 0.31, keyframeValue2: 1.2,
            timelineCount: 6, timelineTime1: 0.1, timelineTime2: 0.2,
            timelineTime3: 0.35, timelineTime4: 0.5, timelineTime5: 0.7, timelineTime6: 0.9,
            timelineXMode: "independent", timelineXTiming: "independent"}};
        const expected = curve === "custom" ? helpers.customBezier(settings)
            : curve === "keyframes" ? helpers.keyframeCurve(helpers.keyframeHandles(settings))
            : helpers.timelineCurve(helpers.timelineHandles(settings));
        for (const channel of motion.channels) {
            const profile = motion.resolve(settings, channel);
            const roles = ["release", "enter", "settle"];
            for (const role of roles) {
                assert.equal(profile.curves[role].type, curve);
                assert.deepEqual(profile.curves[role].points, expected);
            }
            assert.equal(new Set(roles.map(role => profile.curves[role].points)).size, roles.length);
            profile.curves.enter.points[0] = -999;
            assert.deepEqual(profile.curves.release.points, expected);
            assert.deepEqual(profile.curves.settle.points, expected);
            assert.deepEqual(motion.resolve(settings, channel).curves.enter.points, expected);
            for (const state of [{reducedMotion: true}, {animationsEnabled: false}, {motionStrength: 0}]) {
                const reduced = motion.resolve({...settings, ...state}, channel);
                assert.equal(reduced.spatial, false);
                for (const role of roles) assert.equal(reduced.curves[role].type, "cubic");
            }
        }
    }
});
