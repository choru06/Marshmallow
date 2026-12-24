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


test("frame report preserves exact DPR, fractional refresh and live graphics quality", () => {
    const data = {channel:"island", source:"live", scenario:"morph", graphicsQuality:"balanced",
        display:{width:1280,height:800,dpr:1.251,renderer:"opengl"}, captureTargetHz:59.94};
    const record = JSON.parse(motion.frameReportJSON([16,17],59.94,data));
    assert.equal(record.targetHz,59.94);
    assert.equal(record.context.captureTargetHz,59.94);
    assert.equal(record.context.display.dpr,1.251);
    assert.equal(record.context.graphicsQuality,"balanced");
    const invalid = JSON.parse(motion.frameReportJSON([16],60,
        {...data, graphicsQuality:"private", display:{...data.display,width:1280.4}}));
    assert.equal(invalid.context.display,undefined);
    assert.equal(invalid.context.graphicsQuality,undefined);
    const studio = JSON.parse(motion.frameReportJSON([16],60,{...data,source:"curve"}));
    assert.equal(studio.context.graphicsQuality,undefined);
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


test("motion resolution observes live overrides once per call and retains fallback", () => {
    let reads = 0;
    let overrides = {curve: "timeline", timelineCount: 8, timelineXMode: "independent"};
    const input = {
        travel: 27,
        get motionOverrides() { reads++; return overrides; }
    };
    for (const channel of motion.channels) {
        reads = 0;
        assert.deepEqual(motion.resolve(input, channel),
                         motion.resolve({travel: 27, motionOverrides: overrides}, channel));
        assert.equal(reads, 1, channel);
    }
    overrides = {curve: "physics", elasticity: 2};
    assert.deepEqual(motion.resolve(input, "sheet"),
                     motion.resolve({travel: 27, motionOverrides: overrides}, "sheet"));
    for (const value of [undefined, null, 0, "bad", [], false])
        assert.deepEqual(motion.resolve({motionOverrides: value}, "sheet"),
                         motion.resolve({}, "sheet"));
});

test("authored geometry is calculated once and role curves remain independently owned", () => {
    const hooks = {custom: 0, keyframes: 0, timeline: 0};
    const api = new Function("hooks", source.replace(/^\s*\.pragma library\s*$/m, "") +
        "\nconst c=customBezier,k=keyframeCurve,t=timelineCurve;" +
        "customBezier=(...args)=>{hooks.custom++;return c(...args)};" +
        "keyframeCurve=(...args)=>{hooks.keyframes++;return k(...args)};" +
        "timelineCurve=(...args)=>{hooks.timeline++;return t(...args)};" +
        "return {resolve};")(hooks);
    for (const curve of ["custom", "keyframes", "timeline"]) {
        const input = {motionOverrides: {curve, timelineCount: 8}};
        const resolved = api.resolve(input, "controls");
        assert.equal(hooks[curve], 1, curve);
        assert.equal(resolved.curves.enter.type, curve);
        assert.deepEqual(resolved.curves.enter.points, resolved.curves.release.points);
        assert.deepEqual(resolved.curves.enter.points, resolved.curves.settle.points);
        assert.notEqual(resolved.curves.enter.points, resolved.curves.release.points);
        assert.notEqual(resolved.curves.enter.points, resolved.curves.settle.points);
        const original = resolved.curves.settle.points.slice();
        resolved.curves.enter.points[0] = 999;
        assert.deepEqual(resolved.curves.settle.points, original);
        assert.deepEqual(api.resolve(input, "controls").curves.enter.points, original);
        const count = hooks[curve];
        api.resolve({...input, reducedMotion: true}, "controls");
        api.resolve({...input, animationsEnabled: false}, "controls");
        assert.equal(hooks[curve], count);
    }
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
    assert.match(qml("ToastCard.qml"), /onClicked:\s*(?:\{[\s\S]{0,200}?)?card\.requestClose\([^)]*\)/);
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
    assert.match(media, /pickerAvailable: visible && enabled && canPick/);
    assert.match(media, /enabled: card\.pickerOpen && card\.pickerAvailable/);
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
    assert.match(controls, /if \(pose\.running\) return;\s+if \(disclosure\.expanded\) scroller\.scheduleFocusReveal\(\)/);
    const widgets = qml("WidgetBoard.qml");
    assert.match(widgets, /if \(layoutReady && canEnter\) card\.enter\(\)/);
    assert.match(widgets, /presentationActive: board\.canEnter && card\.place !== null/);
    assert.match(widgets, /y: card\.offsetY \+ card\.entryOffsetY/);
    assert.match(widgets, /Math\.max\(-y - offsetY, Math\.min/);
});

test("dock entries and window previews keep stable identity and share presentation motion", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const dock = qml("DockScene.qml");
    assert.match(dock, /id: bubblePose\s+objectName: "dockBubbleTransition"/);
    assert.doesNotMatch(dock, /Behavior on pop\s*\{/);
    assert.match(dock, /bubbleItemForMask: bubble\b/);
    assert.match(qml("DockWindow.qml"), /bubbleItemForMask\.height \* \(1 - bubbleItemForMask\.scale\) \+ bubbleItemForMask\.paintLift/);
    assert.match(dock, /id: iconArrival[\s\S]*?animateOnCompleted: dock\.pinnedReady && scene\.dockShown/);
    assert.match(dock, /ListSync\.syncKeyed\(pinnedRows, "appKey"/);
    assert.match(dock, /id: previewArrival[\s\S]*?presentationActive: dock\.bubbleShown && dock\.bubbleMenu/);
    assert.match(dock, /ListSync\.syncKeyed\(windowCardRows, "windowKey"/);
    assert.match(dock, /id: runningIndicator[\s\S]*?opacity: pinned\.markerPose\.opacity/);
    assert.match(dock, /Behavior on opacity\s*\{\s*enabled: dockMotion\.fade && !runningIndicator\.snappingMotion/);
    assert.match(dock, /runningIndicator\.snappingMotion = true;\s+runningIndicator\.width = Qt\.binding\(\(\) => pinned\.indicatorWidth\);\s+runningIndicator\.splitProgress = Qt\.binding\(\(\) => pinned\.markerPose\.multi \? 1 : 0\);\s+runningIndicator\.opacity = Qt\.binding\(\(\) => pinned\.markerPose\.opacity\);\s+runningIndicator\.snappingMotion = false;/);
});

test("confirmation faces share finite complementary effects and dock order follows real keyed buttons", () => {
    const qml = name => fs.readFileSync(path.join(__dirname, "../companion-shell", name), "utf8");
    const common = qml("ConfirmationMotion.qml");
    assert.match(common, /entryFade: 0\s+exitFade: 0/);
    assert.match(common, /effect: style\.fade \? Math\.max\(0, Math\.min\(1, fadeAmount\)\)/);
    assert.match(qml("templates/InlineConfirmBar.qml"), /enabled: bar\.confirming\s+Accessible\.ignored: !bar\.confirming/);
    assert.match(qml("Controls.qml"), /enabled: controls\.confirming\s+Accessible\.ignored: !controls\.confirming/);
    const dock = qml("DockScene.qml");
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
        assert.match(source, /(?:implicitHeight|optionHeight):\s*(?:Math\.max\()?Design\.touchTarget \+ Design\.spacing\[0\]/);
        assert.match(source, /background: ToolWell\s*\{/);
        assert.doesNotMatch(source, /radius: 14/);
    }
    assert.match(qml("ToolWell.qml"), /theme\.radius \?\? Design\.radius/);
    assert.match(qml("ToolResult.qml"), /theme\.surfaceRoundness \?\? theme\.radius \?\? Design\.radius/);
    const material = qml("mallow-kit/MaterialDecoration.qml");
    assert.match(material, /if \(visible && available && paintTurn && !paintTurn\.running\) paintTurn\.start\(\)/);
    assert.match(material, /Policy\.channels\(material,decoration,effectLayers,gloss,texture/);
    assert.match(material, /onPaintKeyChanged: invalidatePaint\(\)/);
    assert.match(material, /paintTurn\.stop\(\);\s+paintDirty = true/);
    const page = qml("ToolPage.qml");
    assert.match(page, /if \(!presentationActive \|\| scroll\.height <= 0\) return/);
    assert.match(page, /followFocus \?[\s\S]*Geometry\.readingBounds\(/);
});

test("surface lighting uses bounded shared geometry and stable palette tones", () => {
    const lighting = require("./qml_js_loader")("ShadowLighting.js");
    for (const reserved of [0,0.25,0.55,1,1.35,1.5]) {
        const padding = lighting.paddingFor(reserved);
        for (let step=0; step<=150; step++) {
            const depth = step/100;
            for (const strength of [0,0.35,1]) {
                const v = lighting.elevationValues(depth,strength,padding);
                for (const [w,h,r] of [[1,1,0],[48,48,24],[200,100,16],[1920,1080,40]]) {
                    for (let band=0;band<=8;band++) {
                        const p=lighting.bandGeometry(w,h,r,padding,v,band);
                        assert.ok(p.x>=0 && p.y>=0 && p.x+p.width<=w+2*padding+1e-9
                            && p.y+p.height<=h+2*padding+1e-9);
                        assert.ok(p.opacity>=0 && p.opacity<=1);
                        assert.ok(p.radius>=0 && p.radius<=Math.min(p.width,p.height)/2+1e-9);
                    }
                }
            }
        }
    }
    for (const dark of [false,true]) {
        const a=lighting.shadowRgb({r:1,g:0,b:0},dark,false);
        const b=lighting.shadowRgb({r:0,g:1,b:0},dark,false);
        assert.notDeepEqual(a,b);
        assert.deepEqual(lighting.shadowRgb({r:1,g:0,b:0},dark,true),
                         lighting.shadowRgb({r:0,g:1,b:0},dark,true));
        for (const rgb of [a,b,lighting.shadowRgb(null,dark,false)])
            assert.ok(rgb.every(v=>v>=0&&v<0.4));
    }
    assert.equal(lighting.alphaAt(-10,20,100),0);
    assert.equal(lighting.alphaAt(20,20,100),0);
    assert.equal(lighting.alphaAt(120,20,100),1);
});
