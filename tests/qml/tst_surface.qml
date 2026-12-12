// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 1000
    height: 800
    QtObject {
        id: theme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property color stroke: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.24))
        property bool isDark: false
        property bool motionEnabled: true
        property bool reducedMotion: false
        property bool touchGesturesEnabled: true
        property string reachHand: "off"
        property bool fades: true
        property real motionStrength: 1
        property string motionBase: "house"
        property string motionDessert: "marshmallow"
        property var motionOverrides: ({})
        property int durationLimit: 60
        property real travel: motionEnabled && !reducedMotion ? 12 : 0
        property int radius: 16
        property int edgeRadius: 16
        property bool roundedEdges: true
        property string fontFamily: "sans"
        property string settingsMessage: ""
        property string material: "milk"
        property string decoration: "none"
        property var effectLayers: []
        property var surfaceMaterials: ({})
        property int surfaceRoundness: 16
        property var surfaceRadii: ({})
        property int shadowStrength: 100
        property int glossStrength: 60
        property bool highContrast: false
        property bool reduceTransparency: false
        property bool animationsEnabled: true
        property string effectiveGraphicsQuality: graphicsQuality
        property string graphicsQuality: "balanced"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? Math.min(ms, durationLimit) : 0; }
        function surfaceColor(blur, role) { return paper; }
    }
    QtObject { id: clock; property date date: new Date(2026, 11, 2, 10, 30) }
    QtObject {
        id: state
        property var theme: theme
        property var clock: clock
        property string page: "controls"
        property string displayedPage: "controls"
        property color panelColor: theme.paper
        property string actionMessage: ""
        property string deviceMessage: ""
        property string appearanceSection: "appearance"
        property bool calendarOpen: false
        property bool blurAvailable: false
        property bool busy: false
        function openPage(name) { page = name; displayedPage = name; }
        // Live pull from a top chip (ScreenShell.beginPull/trackPull/endPull).
        property string pullPage: ""
        property bool pullActive: false
        property real pullProgress: 0
        property real pullVelocity: 0
        // Standalone wallpaper page (Wave 4A): ScreenShell runs the file chooser.
        property bool wallpaperPicking: false
        property string wallpaperPickerMessage: ""
        property int wallpaperPicks: 0
        function pickWallpaperMedia() { wallpaperPicks += 1; return true; }
    }
    Shell.Surface { id: surface; anchors.fill: parent; stateModel: state }

    Component { id: standaloneHandle; Shell.SheetHandle { x: 30; y: 30 } }
    Component { id: handleSpy; SignalSpy { signalName: "dismissed" } }
    Component {
        id: shadowFixture
        Item {
            width: 200; height: 100
            Shell.SurfaceShadow { objectName: "fixtureShadow"; cornerRadius: 16; strength: 1 }
        }
    }

    TestCase {
        name: "TabletSheets"
        when: windowShown
        property var pendingTouch: null
        function cleanup() {
            if (pendingTouch) release(pendingTouch);
            surface.cancelGestures();
        }
        function init() {
            theme.motionEnabled = true;
            theme.reducedMotion = false;
            theme.glossStrength = 60;
            theme.highContrast = false;
            theme.reduceTransparency = false;
            theme.animationsEnabled = true;
            theme.effectiveGraphicsQuality = Qt.binding(() => theme.graphicsQuality);
            theme.graphicsQuality = "balanced";
            theme.touchGesturesEnabled = true;
            theme.reachHand = "off";
            theme.motionBase = "house";
            theme.motionDessert = "marshmallow";
            theme.motionOverrides = {};
            surface.sharedSourceRect = Qt.rect(0, 0, 0, 0);
            surface.sharedSourceRadius = 0;
            theme.durationLimit = 60;
            surface.reveal = 1;
            surface.sheetOrigin = "";
            state.busy = false;
            state.pullActive = false;
            state.pullPage = "";
            state.pullProgress = 0;
            state.pullVelocity = 0;
            root.width = 1000;
            root.height = 800;
            state.openPage("controls");
            surface.cancelGestures();
            surface.forceActiveFocus();
            wait(100);
        }
        function grip() { return findChild(surface, surface.fromTop || surface.reachable ? "sheetTopGrip" : "sheetBottomGrip"); }
        function point(item) { return item.mapToItem(root, item.width / 2, item.height / 2); }
        function begin(item, dx, dy) {
            const p = point(item);
            const seq = touchEvent(root);
            seq.press(0, root, p.x, p.y).commit();
            wait(20);
            seq.move(0, root, p.x + dx / 3, p.y + dy / 3).commit();
            wait(20);
            seq.move(0, root, p.x + dx, p.y + dy).commit();
            wait(20);
            pendingTouch = {sequence: seq, x: p.x + dx, y: p.y + dy};
            return pendingTouch;
        }
        function release(touch) { touch.sequence.release(0, root, touch.x, touch.y).commit(); pendingTouch = null; wait(30); }
        function test_sheet_corner_is_concentric_with_the_inset_panel() {
            theme.motionEnabled = false;
            theme.animationsEnabled = false;
            try {
                for (const screenWidth of [360, 1000]) {
                    root.width = screenWidth;
                    for (const radius of [8, 16, 24, 40]) {
                        theme.surfaceRadii = ({panel:radius, control:8});
                        tryCompare(surface, "panelRadius", radius + surface.pad);
                    }
                }
                state.openPage("apps");
                tryCompare(surface, "panelRadius", 0);
            } finally {
                theme.surfaceRadii = ({});
            }
        }
        function test_reach_layout_bottom_side_and_keyboard_buttons() {
            theme.motionEnabled = false;
            theme.animationsEnabled = false;
            root.width = 800;
            root.height = 1000;
            state.openPage("controls");
            surface.sheetOrigin = "status";
            theme.reachHand = "left";
            tryVerify(() => surface.reachable && !surface.fromTop && !surface.chipMorph);
            tryVerify(() => Math.abs(surface.panelBounds.x - surface.inset) < 1);
            tryVerify(() => Math.abs(surface.panelBounds.y + surface.panelBounds.height + surface.inset - root.height) < 1);
            const close = findChild(surface, "reachCloseButton");
            verify(close.visible && close.width >= 48 && close.height >= 48);
            theme.reachHand = "right";
            tryVerify(() => Math.abs(surface.panelBounds.x + surface.panelBounds.width + surface.inset - root.width) < 1);
            theme.touchGesturesEnabled = false;
            verify(close.visible);
            close.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(state, "page", "");
        }
        function test_reach_mode_cancels_old_grip_and_preserves_full_launcher() {
            const held = begin(grip(), 0, -110);
            theme.reachHand = "left";
            release(held);
            compare(state.page, "controls");
            state.openPage("apps");
            tryVerify(() => surface.full && !surface.reachable);
            theme.reachHand = "right";
            verify(!surface.reachable);
            state.openPage("appearance");
            tryVerify(() => surface.reachable);
            const back = findChild(surface, "reachBackButton");
            verify(back.visible && back.width >= 48 && back.height >= 48);
            back.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(state, "page", "controls");
        }
        function test_gpu_trail_policy_stops_decorative_work_without_changing_shadow_padding() {
            const host = createTemporaryObject(shadowFixture, root);
            verify(host !== null);
            const shadow = findChild(host,"fixtureShadow");
            shadow.theme = theme;
            shadow.motionBlurStrength = 1;
            shadow.velocityX = 2000;
            const padding = shadow.padding;
            compare(shadow.trailPolicyAllowed,true);
            for (const property of ["highContrast","reduceTransparency","reducedMotion"]) {
                theme[property] = true;
                compare(shadow.trailPolicyAllowed,false);
                compare(shadow.gpuTrailAvailable,false);
                compare(shadow.trailVector,[0,0]);
                compare(shadow.padding,padding);
                theme[property] = false;
                compare(shadow.trailPolicyAllowed,true);
            }
            theme.effectiveGraphicsQuality = "simple";
            compare(shadow.trailPolicyAllowed,false);
            compare(shadow.gpuTrailAvailable,false);
            theme.effectiveGraphicsQuality = Qt.binding(() => theme.graphicsQuality);
            compare(shadow.trailPolicyAllowed,true);
            theme.animationsEnabled = false;
            compare(shadow.trailPolicyAllowed,false);
            theme.animationsEnabled = true;
            host.visible = false;
            compare(shadow.trailPolicyAllowed,false);
            host.visible = true;
            compare(shadow.trailPolicyAllowed,true);
            shadow.motionBlurStrength = 0;
            compare(shadow.trailPolicyAllowed,false);
            compare(shadow.padding,padding);
        }
        // C17: a scroll attempt beside the sheet must not close it on release.
        function test_backdrop_drag_keeps_the_sheet_open() {
            const backdrop = findChild(surface, "sheetBackdrop");
            verify(backdrop !== null);
            mousePress(backdrop, 40, 300);
            for (let step = 1; step <= 6; ++step) mouseMove(backdrop, 40, 300 + step * 10);
            mouseRelease(backdrop, 40, 360);
            compare(state.page, "controls", "a drag is not a tap");
            mouseClick(backdrop, 40, 300);
            compare(state.page, "", "a tap still closes the sheet");
        }
        function test_local_pair_pad_commits_on_last_release_and_is_opt_in() {
            const pad = findChild(surface, "sheetPairPad");
            verify(pad !== null);
            compare(pad.visible, false);
            theme.motionOverrides = {sheetPinchInAction: "close", sheetPinchOutAction: "apps"};
            theme.reducedMotion = true;
            tryCompare(pad, "visible", true);
            const x = pad.width/2, y = pad.height/2;
            let touch = touchEvent(pad);
            touch.press(0,pad,x-30,y).press(1,pad,x+30,y).commit();
            touch.move(0,pad,x-10,y).move(1,pad,x+10,y).commit();
            tryCompare(pad, "candidate", -1);
            compare(state.page, "controls");
            touch.release(0,pad,x-10,y).stationary(1).commit();
            compare(state.page, "controls");
            touch.release(1,pad,x+10,y).commit();
            tryCompare(state, "page", "");
            state.openPage("controls");
            tryCompare(pad, "visible", true);
            touch = touchEvent(pad);
            touch.press(0,pad,x-30,y).press(1,pad,x+30,y).commit();
            touch.move(0,pad,x-56,y).move(1,pad,x+56,y).commit();
            tryCompare(pad, "candidate", 1);
            touch.stationary(0).stationary(1).press(2,pad,x,y+30).commit();
            touch.release(0,pad,x-56,y).release(1,pad,x+56,y).release(2,pad,x,y+30).commit();
            compare(state.page, "controls");
            touch = touchEvent(pad);
            touch.press(0,pad,x-30,y).press(1,pad,x+30,y).commit();
            touch.move(0,pad,x-56,y).move(1,pad,x+56,y).commit();
            tryCompare(pad, "candidate", 1);
            touch.release(0,pad,x-56,y).release(1,pad,x+56,y).commit();
            tryCompare(state, "page", "apps");
            compare(pad.visible, false);
        }
        function test_local_three_finger_pad_is_exclusive_and_release_only() {
            const pad=findChild(surface,"sheetPairPad");
            theme.reducedMotion=true;
            theme.motionOverrides={sheetContactMode:"three",sheetThreeLeftAction:"close",sheetThreeRightAction:"apps",
                sheetPinchInAction:"close",sheetPinchOutAction:"apps"};
            tryCompare(pad,"visible",true);
            verify(pad.triple);
            const x=pad.width/2-25,y=pad.height/2;
            let touch=touchEvent(pad);
            // Two contacts cannot trigger the pinch action in triple mode.
            touch.press(0,pad,x-24,y).press(1,pad,x+24,y).commit();
            touch.move(0,pad,x-8,y).move(1,pad,x+8,y).commit();
            touch.release(0,pad,x-8,y).release(1,pad,x+8,y).commit();
            compare(state.page,"controls");
            touch=touchEvent(pad);
            touch.press(0,pad,x-24,y).press(1,pad,x+24,y).press(2,pad,x,y+24).commit();
            touch.move(0,pad,x+26,y).move(1,pad,x+74,y).move(2,pad,x+50,y+24).commit();
            tryCompare(pad,"candidate",1);
            touch.release(0,pad,x+26,y).stationary(1).stationary(2).commit();
            compare(state.page,"controls");
            touch.release(1,pad,x+74,y).stationary(2).commit();
            compare(state.page,"controls");
            touch.release(2,pad,x+50,y+24).commit();
            tryCompare(state,"page","apps");
        }
        function test_multifinger_mode_and_page_change_cancel_pending_candidate() {
            const pad=findChild(surface,"sheetPairPad");
            theme.reducedMotion=true;
            theme.motionOverrides={sheetContactMode:"three",sheetThreeLeftAction:"close",sheetThreeRightAction:"apps",
                sheetPinchInAction:"close",sheetPinchOutAction:"apps"};
            tryCompare(pad,"visible",true);
            const x=pad.width/2-25,y=pad.height/2;
            let touch=touchEvent(pad);
            touch.press(0,pad,x-24,y).press(1,pad,x+24,y).press(2,pad,x,y+24).commit();
            touch.move(0,pad,x+26,y).move(1,pad,x+74,y).move(2,pad,x+50,y+24).commit();
            tryCompare(pad,"candidate",1);
            theme.motionOverrides={sheetPinchInAction:"close",sheetPinchOutAction:"apps"};
            touch.release(0,pad,x+26,y).release(1,pad,x+74,y).release(2,pad,x+50,y+24).commit();
            compare(state.page,"controls");
            compare(pad.candidate,0);
            touch=touchEvent(pad);
            touch.press(0,pad,x-30,y).press(1,pad,x+30,y).commit();
            touch.move(0,pad,x-10,y).move(1,pad,x+10,y).commit();
            tryCompare(pad,"candidate",-1);
            state.openPage("appearance");
            touch.release(0,pad,x-10,y).release(1,pad,x+10,y).commit();
            compare(state.page,"appearance");
        }

        function test_local_pad_cancel_retires_contact_ownership() {
            const pad=findChild(surface,"sheetPairPad");
            const area=findChild(surface,"sheetContactTouchArea");
            verify(area !== null);
            theme.reducedMotion=true;
            theme.motionOverrides={sheetPinchInAction:"close"};
            tryCompare(pad,"ready",true);
            const x=pad.width/2,y=pad.height/2;
            // Exercise the canceled signal and the following empty update.
            const start=[{pointId:0,x:x-30,y:y},{pointId:1,x:x+30,y:y}];
            const moved=[{pointId:0,x:x-10,y:y},{pointId:1,x:x+10,y:y}];
            pad.update(start);
            pad.update(moved);
            compare(pad.candidate,-1);
            area.canceled([]);
            compare(pad.session.stage,"idle");
            pad.update([]);
            compare(state.page,"controls");
            let touch=touchEvent(pad);
            touch.press(0,pad,x-30,y).press(1,pad,x+30,y).commit();
            touch.move(0,pad,x-10,y).move(1,pad,x+10,y).commit();
            tryCompare(pad,"candidate",-1);
            touch.release(0,pad,x-10,y).release(1,pad,x+10,y).commit();
            tryCompare(state,"page","");
        }

        function test_local_pad_disabled_terminal_update_cannot_commit_or_stick() {
            const pad=findChild(surface,"sheetPairPad");
            theme.reducedMotion=true;
            theme.motionOverrides={sheetPinchInAction:"close"};
            tryCompare(pad,"ready",true);
            const x=pad.width/2,y=pad.height/2;
            const start=[{pointId:0,x:x-30,y:y},{pointId:1,x:x+30,y:y}];
            const moved=[{pointId:0,x:x-10,y:y},{pointId:1,x:x+10,y:y}];
            pad.update(start);
            pad.update(moved);
            compare(pad.candidate,-1);
            theme.motionOverrides={};
            tryCompare(pad,"ready",false);
            pad.update(moved);
            compare(pad.session.stage,"blocked");
            pad.update([]);
            compare(pad.session.stage,"idle");
            compare(state.page,"controls");
            theme.motionOverrides={sheetPinchInAction:"close"};
            tryCompare(pad,"ready",true);
            pad.update(start);
            pad.update(moved);
            compare(pad.candidate,-1);
            pad.abort();
            pad.update(moved);
            compare(pad.session.stage,"blocked");
            pad.update([]);
            compare(pad.session.stage,"idle");
            compare(state.page,"controls");
        }

        function test_local_pair_sensitivity_is_live_and_cancels_old_session() {
            const pad=findChild(surface,"sheetPairPad");
            theme.reducedMotion=true;
            theme.motionOverrides={sheetPinchInAction:"close",sheetPairSensitivity:1.5};
            tryCompare(pad,"visible",true);
            compare(pad.sensitivity,1.5);
            const x=pad.width/2,y=pad.height/2;
            let touch=touchEvent(pad);
            touch.press(0,pad,x-30,y).press(1,pad,x+30,y).commit();
            touch.move(0,pad,x-21,y).move(1,pad,x+21,y).commit();
            tryCompare(pad,"candidate",-1);
            theme.motionOverrides={sheetPinchInAction:"close",sheetPairSensitivity:0.75};
            touch.release(0,pad,x-21,y).release(1,pad,x+21,y).commit();
            compare(state.page,"controls");
            touch=touchEvent(pad);
            touch.press(0,pad,x-30,y).press(1,pad,x+30,y).commit();
            touch.move(0,pad,x-21,y).move(1,pad,x+21,y).commit();
            compare(pad.candidate,0);
            touch.release(0,pad,x-21,y).release(1,pad,x+21,y).commit();
            compare(state.page,"controls");
        }
        function test_local_corner_pad_never_overlaps_panel_and_commits_on_release() {
            const pad=findChild(surface,"sheetPairPad");
            theme.reducedMotion=true;
            theme.motionOverrides={sheetContactMode:"corner",sheetCornerAction:"close"};
            tryCompare(pad,"visible",true);
            verify(pad.corner);
            const panel=surface.panelBounds;
            verify(pad.x+pad.width<=panel.x || pad.x>=panel.x+panel.width);
            const x=pad.useLeft?12:pad.width-12, y=pad.height-12,dx=pad.useLeft?42:-42;
            let touch=touchEvent(pad);
            touch.press(0,pad,x,y).commit();
            touch.move(0,pad,x+dx,y-42).commit();
            tryCompare(pad,"candidate",1);
            compare(state.page,"controls");
            touch.move(0,pad,x,y).commit();
            touch.release(0,pad,x,y).commit();
            compare(state.page,"controls");
            touch=touchEvent(pad);
            touch.press(0,pad,x,y).commit();
            touch.move(0,pad,x+dx,y-42).commit();
            tryCompare(pad,"candidate",1);
            touch.release(0,pad,x+dx,y-42).commit();
            tryCompare(state,"page","");
            state.openPage("controls");
            root.width=400;
            tryCompare(pad,"visible",false);
        }
        function test_local_pad_layout_across_orientation_and_page_width() {
            const pad=findChild(surface,"sheetPairPad");
            theme.reducedMotion=true;
            for(const kind of ["auto","three","corner"]){
                theme.motionOverrides={sheetContactMode:kind,sheetCornerAction:"close",sheetThreeLeftAction:"close",sheetPinchInAction:"close"};
                for(const size of [[400,800],[800,400],[1000,800],[800,1000],[1280,720]]){
                    root.width=size[0]; root.height=size[1];
                    for(const page of ["controls","appearance","apps"]){
                        state.openPage(page);
                        wait(100);
                        if(page==="apps") verify(!pad.visible);
                        if(!pad.visible) continue;
                        const b=surface.panelBounds;
                        verify(pad.x>=surface.inset && pad.y>=surface.inset);
                        verify(pad.x+pad.width<=root.width-surface.inset+0.01);
                        verify(pad.y+pad.height<=root.height-surface.inset+0.01);
                        verify(pad.x+pad.width<=b.x-surface.inset+0.01
                            || pad.x>=b.x+b.width+surface.inset-0.01);
                    }
                }
            }
            root.width=400; root.height=800;
            state.openPage("controls");
            tryCompare(pad,"visible",false);
        }
        function test_shadow_switch_keeps_raster_fallback_and_geometry() {
            const fixture = createTemporaryObject(shadowFixture, root);
            verify(fixture !== null);
            const shadow = findChild(fixture, "fixtureShadow");
            verify(shadow !== null);
            tryVerify(() => findChild(shadow, "shadowRaster") !== null);
            const padding = shadow.padding;
            shadow.sceneGraphEnabled = true;
            tryVerify(() => findChild(shadow, "shadowSceneGraph") !== null);
            tryVerify(() => findChild(shadow, "shadowRaster") === null);
            compare(shadow.padding, padding);
            const layer = findChild(shadow, "shadowGeometryLayer-8");
            verify(layer !== null);
            compare(layer.width, 200);
            compare(layer.height, 100);
            fixture.width = 300;
            tryCompare(layer, "width", 300);
            shadow.depth = 0;
            compare(findChild(shadow, "shadowSceneGraph").visible, false);
            const cached = findChild(shadow, "shadowSceneGraph");
            shadow.sceneGraphEnabled = false;
            // Zero depth has no paint demand. Keep the hidden graph cache,
            // and only instantiate the raster when elevation returns.
            wait(50);
            compare(findChild(shadow, "shadowRaster"), null);
            compare(findChild(shadow, "shadowSceneGraph"), cached);
            compare(cached.visible, false);
            shadow.depth = 1;
            tryVerify(() => findChild(shadow, "shadowRaster") !== null);
            tryVerify(() => findChild(shadow, "shadowSceneGraph") === null);
            compare(shadow.padding, padding);
            verify(findChild(shadow, "shadowRaster").visible);
        }
        function test_shadow_contact_core_redistributes_existing_bands() {
            const fixture = createTemporaryObject(shadowFixture, root);
            const shadow = findChild(fixture, "fixtureShadow");
            shadow.paddingDepth = 1;
            const size = Qt.size(shadow.width, shadow.height);
            const padding = shadow.padding;
            shadow.sceneGraphEnabled = true;
            tryVerify(() => findChild(shadow,"shadowGeometryLayer-0") !== null);
            let previousShare = 1;
            for (const depth of [0.25,0.55,1]) {
                shadow.depth = depth;
                let core = 0, total = 0, remaining = 1;
                for (let i=0; i<9; ++i) {
                    const band = findChild(shadow,"shadowGeometryLayer-"+i);
                    const weight = -Math.log(1-band.opacity);
                    if (i >= 6) core += weight; // indices 6..8 are bands 2..0
                    total += weight;
                    remaining *= 1-band.opacity;
                }
                const share = core/total;
                verify(share < previousShare);
                previousShare = share;
                fuzzyCompare(1-remaining, shadow.elevationValues(depth).opacity, 0.000001);
                compare(shadow.padding,padding);
                compare(Qt.size(shadow.width,shadow.height),size);
            }
            shadow.strength = 0;
            compare(findChild(shadow,"shadowSceneGraph").visible,false);
            shadow.strength = 1;
            shadow.sceneGraphEnabled = false;
            tryVerify(() => findChild(shadow,"shadowRaster") !== null);
            compare(shadow.padding,padding);
            compare(Qt.size(shadow.width,shadow.height),size);
        }
        function test_shadow_bands_fit_fixed_padding_at_every_elevation() {
            const fixture = createTemporaryObject(shadowFixture, root);
            const shadow = findChild(fixture, "fixtureShadow");
            shadow.paddingDepth = 1;
            const padding = shadow.padding;
            shadow.sceneGraphEnabled = true;
            tryVerify(() => findChild(shadow,"shadowGeometryLayer-0") !== null);
            for (const depth of [0.25,0.55,1,1.35,1.5]) {
                shadow.depth = depth;
                compare(shadow.padding,padding);
                for (let i=0; i<9; ++i) {
                    const band = findChild(shadow,"shadowGeometryLayer-"+i);
                    verify(band.x >= 0 && band.y >= 0);
                    verify(band.x + band.width <= shadow.width + 0.01);
                    verify(band.y + band.height <= shadow.height + 0.01);
                    verify(band.opacity >= 0 && band.opacity <= 1);
                }
            }
            shadow.sceneGraphEnabled = false;
            tryVerify(() => findChild(shadow,"shadowRaster") !== null);
            compare(shadow.padding,padding);
        }
        function test_handle_closes_from_keyboard_and_assistive_press() {
            const handle = createTemporaryObject(standaloneHandle, root, {theme: theme});
            const spy = createTemporaryObject(handleSpy, root, {target: handle});
            handle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(spy.count, 1, "Return closes, as the description promises");
            keyClick(Qt.Key_Enter, Qt.KeypadModifier);
            compare(spy.count, 2, "keypad Enter closes too");
            keyClick(Qt.Key_Space);
            compare(spy.count, 3);
            handle.Accessible.pressAction();
            compare(spy.count, 4, "one assistive press closes once");
            compare(handle.Accessible.role, Accessible.Button);
        }
        function test_standalone_handle() {
            const handle = createTemporaryObject(standaloneHandle, root, {theme: theme});
            waitForRendering(handle);
            const touch = begin(handle, 0, 120);
            verify(handle.gesture.active, "standalone handle active");
            release(touch);
        }
        // C31: the grip follows the sheet's motion recipe, like every other control.
        function test_actual_sheet_glass_fallback_keeps_input_and_geometry() {
            const shadow=findChild(surface,"sheetGestureShadow");
            verify(shadow!==null);
            const body=shadow.parent.parent;
            const pad=shadow.padding, bounds=surface.panelBounds;
            theme.motionOverrides={surfaceGlass:1};
            compare(body.glassStrength,1);
            compare(body.gpuGlassSurface,false);
            compare(findChild(body,"surfaceGlassShader").active,false);
            compare(shadow.padding,pad);
            compare(surface.panelBounds,bounds);
            theme.motionOverrides={surfaceGlass:1,motionQuality:"economy"};
            compare(body.glassStrength,0);
        }
        function test_actual_sheet_gpu_trail_has_software_fallback() {
            const shadow=findChild(surface,"sheetGestureShadow");
            verify(shadow!==null);
            const pad=shadow.padding;
            theme.motionOverrides={surfaceMotionBlur:1};
            compare(shadow.motionBlurStrength,1);
            compare(shadow.gpuTrailAvailable,false);
            compare(findChild(shadow,"surfaceMotionBlurShader").active,false);
            const touch=begin(grip(),0,-40);
            compare(shadow.trailVector,[0,0]);
            compare(shadow.padding,pad);
            release(touch);
            theme.reducedMotion=true;
            compare(shadow.motionBlurStrength,0);
        }
        function test_grip_does_not_stretch_without_spatial_motion() {
            const handle = createTemporaryObject(standaloneHandle, root, {theme: theme});
            waitForRendering(handle);
            const bar = findChild(handle, "sheetGrip");
            let touch = begin(handle, 0, 60);
            verify(handle.gesture.active);
            verify(bar.width > 44, "with motion the grip stretches");
            release(touch);
            theme.motionStrength = 0;
            touch = begin(handle, 0, 60);
            verify(handle.gesture.active, "the gesture still works");
            compare(bar.width, 44, "motion strength 0 keeps the grip still");
            release(touch);
            theme.motionStrength = 1;
        }
        function test_grip_detent_follows_release_candidate_without_extra_motion() {
            const handle = createTemporaryObject(standaloneHandle, root,
                {theme: theme, y: 200, direction: 1});
            const spy = createTemporaryObject(handleSpy, root, {target: handle});
            const mark = findChild(handle, "sheetGripDetent");
            const bar = findChild(handle, "sheetGrip");
            verify(mark && bar);
            waitForRendering(handle);
            verify(!mark.visible);
            theme.reduceTransparency = true;
            compare(bar.opacity, 1);
            theme.reducedMotion = true;
            handle.gesture.holdDuration = 0;
            const touch = begin(handle, 0, 120);
            tryVerify(() => handle.gesture.releaseCandidate !== 0 && mark.visible);
            compare(spy.count, 0);
            verify(mark.width <= handle.width);
            release(touch);
            compare(spy.count, 1);
            verify(!mark.visible);
        }
        function test_grip_hold_grains_and_diffuse_finish_follow_real_state() {
            const handle = createTemporaryObject(standaloneHandle, root,
                {theme: theme, y: 200, direction: 1});
            const spy = createTemporaryObject(handleSpy, root, {target: handle});
            const mark = findChild(handle, "sheetGripDetent");
            const grain = findChild(handle, "sheetGripLeftGrain");
            const light = findChild(handle, "sheetGripDiffuseLight");
            verify(mark && grain && light);
            waitForRendering(handle);
            verify(light.visible);
            theme.glossStrength = 0;
            compare(light.visible, false);
            theme.glossStrength = 60;
            theme.reduceTransparency = true;
            compare(light.visible, false);
            theme.reduceTransparency = false;
            theme.graphicsQuality = "simple";
            compare(light.visible, false);
            theme.graphicsQuality = "balanced";
            theme.reducedMotion = true;
            theme.highContrast = true;
            compare(light.visible, false);
            handle.gesture.holdDuration = 350;
            let touch = begin(handle, 0, 120);
            verify(handle.gesture.awaitingHold);
            verify(mark.visible && !mark.ready);
            compare(grain.border.width, 1);
            compare(spy.count, 0);
            tryVerify(() => mark.ready, 1000);
            compare(grain.border.width, 0);
            compare(spy.count, 0);
            release(touch);
            compare(spy.count, 1);
            verify(!mark.visible);
        }
        function test_grip_large_caption_and_constrained_target_do_not_overlap() {
            const handle=createTemporaryObject(standaloneHandle,root,{theme:theme,width:48,height:48,y:200});
            const bar=findChild(handle,"sheetGrip"), hint=findChild(handle,"sheetGestureHint");
            const original=theme.typeScale;
            try {
                theme.typeScale={caption:30,control:32,body:34};
                for (const direction of [1,-1]) {
                    handle.direction=direction;
                    const touch=begin(handle,0,60*direction);
                    verify(handle.gesture.active);
                    verify(bar.x>=-0.001 && bar.x+bar.width<=handle.width+0.001);
                    verify(bar.y>=0 && bar.y+bar.height<=handle.height+0.001);
                    if (hint.visible)
                        verify(direction>0?bar.y+bar.height<=hint.y:bar.y>=hint.y+hint.height);
                    verify(handle.Accessible.description.includes(handle.gestureHint));
                    release(touch);
                }
                handle.width=20; handle.height=12;
                verify(bar.width<=20 && bar.y+bar.height<=12.001);
            } finally { theme.typeScale=original; }
        }
        function test_grip_large_text_and_narrow_width_stay_inside_reserved_space() {
            const original = theme.typeScale;
            theme.typeScale = ({caption: 32, control: 15, body: 16});
            try {
                const handle = createTemporaryObject(standaloneHandle, root,
                    {theme: theme, width: 80, y: 200});
                waitForRendering(handle);
                const bar = findChild(handle, "sheetGrip");
                const hint = findChild(handle, "sheetGestureHint");
                verify(handle.height > 48);
                const height = handle.height;
                for (const direction of [1,-1]) {
                    handle.direction = direction;
                    const touch = begin(handle, 0, direction*60);
                    verify(handle.gesture.active);
                    compare(handle.height,height);
                    verify(bar.width <= handle.width-8);
                    verify(hint.visible);
                    if (direction > 0) verify(bar.y+bar.height+4 <= hint.y);
                    else verify(hint.y+hint.height+4 <= bar.y);
                    release(touch);
                }
                handle.width = 48;
                verify(bar.width <= 40);
            } finally {
                theme.typeScale = original;
            }
        }

        function test_grip_cancel_preserves_constrained_painted_pose() {
            const original=theme.typeScale;
            try {
                theme.typeScale=({caption:32,control:15,body:16});
                theme.durationLimit=1000;
                const handle=createTemporaryObject(standaloneHandle,root,
                    {theme:theme,width:176,y:200});
                // The measured hint must leave exactly one pixel of paint
                // room; a fixed 48px could instead hide a wrapped large hint.
                verify(handle.implicitHeight>48);
                handle.height=handle.implicitHeight-15;
                waitForRendering(handle);
                const bar=findChild(handle,"sheetGrip");
                const hint=findChild(handle,"sheetGestureHint");
                for (const direction of [1,-1]) {
                    handle.direction=direction;
                    const touch=begin(handle,0,direction*60);
                    verify(handle.gesture.active);
                    verify(handle.hintReveal===1);
                    verify(bar.height<=2.001,"the measured hint constrains the held foam");
                    const before={x:bar.x,y:bar.y,width:bar.width,height:bar.height};
                    handle.gesture.cancel();
                    verify(!hint.visible);
                    fuzzyCompare(bar.y,before.y,0.01);
                    fuzzyCompare(bar.width,before.width,0.01);
                    fuzzyCompare(bar.height,before.height,0.01);
                    release(touch);
                    tryCompare(handle,"hintReveal",0,2000);
                    fuzzyCompare(bar.y,(handle.height-bar.height)/2,0.01);
                    theme.reducedMotion=true;
                    compare(handle.paintedProgress,0);
                    theme.reducedMotion=false;
                }
            } finally { theme.typeScale=original; }
        }
        function test_grip_area_direction_and_interruption() {
            const handle = createTemporaryObject(standaloneHandle, root, {theme: theme, direction: 1, y: 200});
            waitForRendering(handle);
            const bar = findChild(handle, "sheetGrip");
            const hint = findChild(handle, "sheetGestureHint");
            verify(bar !== null && hint !== null);
            const origin = point(handle);
            theme.durationLimit = 1000;
            let touch = begin(handle, 0, 60);
            verify(handle.gesture.active);
            verify(bar.width > 44);
            fuzzyCompare(bar.width*bar.height - (1-Math.PI/4)*bar.height*bar.height,
                         44*5 - (1-Math.PI/4)*25, 0.001);
            verify(bar.y + bar.height <= hint.y, "downward grip and hint cannot overlap");
            compare(point(handle), origin);
            theme.reducedMotion = true;
            compare(bar.width, 44);
            fuzzyCompare(bar.height, 5, 0.001);
            verify(bar.y + bar.height <= hint.y);
            release(touch);
            tryCompare(hint, "visible", false);
            compare(bar.width, 44);
            theme.reducedMotion = false;
            handle.direction = -1;
            touch = begin(handle, 0, -60);
            verify(handle.gesture.active);
            verify(hint.y + hint.height <= bar.y, "upward grip and hint cannot overlap");
            wait(180);
            release(touch);
            theme.motionStrength = 0;
            compare(bar.width, 44);
            fuzzyCompare(bar.height, 5, 0.001);
            wait(150);
            compare(bar.width, 44, "old settle cannot resume after a recipe change");
            theme.motionStrength = 1;
        }
        function test_short_pull_follows_finger_and_returns() {
            const input = grip().gesture;
            const initial = point(input);
            const touch = begin(grip(), 0, -40);
            verify(surface.dragging);
            verify(surface.dragY < -20, "sheet follows the finger without animated lag");
            compare(Math.round(point(input).y), Math.round(initial.y), "input target stays fixed while the painted sheet moves");
            wait(180); // A held short pull is not a flick.
            release(touch);
            compare(state.page, "controls");
            tryCompare(surface, "dragY", 0);
        }
        function test_upward_control_sheet_dismisses_only_on_release() {
            const touch = begin(grip(), 0, -120);
            compare(state.page, "controls");
            release(touch);
            compare(state.page, "");
            verify(surface.closingOffset < -80, "release position is preserved during exit");
        }
        function test_committed_pull_keeps_pose_and_clears_its_own_edge() {
            theme.durationLimit = 1200;
            theme.motionOverrides = {sheetFactor: 2, gestureSettleFactor: 1.5};
            const touch = begin(grip(), 0, -120);
            const held = surface.dragY;
            wait(180);
            touch.sequence.release(0, root, touch.x, touch.y).commit();
            pendingTouch = null;
            compare(state.page, "");
            fuzzyCompare(surface.closingOffset, held, 2);
            verify(surface.presentationAnimating, "the closing surface stays alive");
            wait(80);
            verify(surface.closingOffset < held, "the sheet continues toward the pull edge");
            tryVerify(() => !surface.presentationAnimating, 2500);
            verify(surface.closingOffset <= -surface.panelBounds.height, "the sheet is fully off its edge");
            state.openPage("controls");
            compare(surface.closingOffset, 0);
            compare(surface.dragY, 0);
        }
        function test_downward_app_sheet_dismisses() {
            state.openPage("apps");
            wait(100);
            const touch = begin(grip(), 0, 120);
            compare(state.page, "apps");
            release(touch);
            compare(state.page, "");
        }
        function test_shared_element_morph_preserves_logical_page_and_stops() {
            theme.durationLimit = 1200;
            theme.motionOverrides = {sheetSharedElement: 1};
            state.page = "";
            wait(50);
            surface.sharedSourceRect = Qt.rect(20, 10, 100, 32);
            surface.sharedSourceRadius = 16;
            state.openPage("controls");
            const shape = findChild(surface, "sheetSharedElement");
            verify(surface.sharedAnimating && shape.visible && !shape.enabled);
            compare(state.page, "controls");
            verify(surface.panelBounds.width > shape.width, "the target layout is not shrunk into the source");
            tryCompare(surface, "sharedAnimating", false, 2000);
            compare(shape.visible, false);
            compare(surface.sharedContentOpacity, 1);
            state.page = "";
            theme.reducedMotion = true;
            state.openPage("controls");
            compare(surface.sharedAnimating, false);
            compare(shape.visible, false);
        }
        function test_predictive_back_shows_real_destination_and_cancels() {
            state.openPage("tips");
            wait(100);
            const back = findChild(surface, "sheetBackGesture");
            const touch = begin(back, 40, 0);
            verify(surface.predictiveVisible);
            compare(surface.previewPage, "controls");
            const destination = findChild(surface, "sheetPredictiveDestination");
            const loader = findChild(surface, "sheetPredictivePage");
            verify(destination.visible && !destination.enabled);
            tryCompare(loader, "status", Loader.Ready);
            verify(loader.item !== null);
            compare(state.page, "tips", "preview must not navigate");
            wait(180);
            release(touch);
            compare(state.page, "tips");
            tryCompare(surface, "dragX", 0, 2000);
            tryCompare(surface, "previewPage", "");
            compare(destination.visible, false);
            theme.reducedMotion = true;
            const next = begin(back, 125, 0);
            compare(surface.predictiveVisible, false);
            release(next);
            compare(state.page, "controls");
        }
        function test_shortcut_guide_is_a_sub_page_of_controls() {
            state.openPage("shortcuts");
            wait(100);
            compare(findChild(surface, "sheetTitle").text, "키보드 단축키");
            const loader = findChild(surface, "sheetPage");
            tryCompare(loader, "status", Loader.Ready);
            tryVerify(() => findChild(loader.item, "shortcutGuideScroll") !== null);
            verify(findChild(loader.item, "shortcut_global_apps") !== null);
            surface.forceActiveFocus();
            keyClick(Qt.Key_Escape);
            compare(state.page, "controls", "Esc returns to the control center first");
        }
        function test_predictive_back_releases_destination_on_recipe_edit() {
            state.openPage("tips");
            wait(100);
            const back = findChild(surface, "sheetBackGesture");
            const touch = begin(back, 125, 0);
            verify(surface.predictiveVisible);
            theme.motionOverrides = {sheetBackPreview: 0};
            compare(surface.previewPage, "");
            release(touch);
            compare(state.page, "tips");
            compare(surface.predictiveVisible, false);
        }
        function test_header_swipe_goes_back_without_closing() {
            state.openPage("tips");
            wait(100);
            const back = findChild(surface, "sheetBackGesture");
            const touch = begin(back, 125, 0);
            verify(surface.dragX > 30);
            const held = surface.dragX;
            // release() waits 30ms, enough for a short test animation to have
            // travelled significantly. Capture the synchronous handoff first.
            touch.sequence.release(0, root, touch.x, touch.y).commit();
            pendingTouch = null;
            compare(state.page, "controls");
            compare(surface.previewPage, "");
            fuzzyCompare(surface.dragX, held, 2);
            wait(30);
            verify(surface.dragX < held, "the new page has begun its return");
            tryCompare(surface, "dragX", 0, 2000);
            tryCompare(surface, "backAlignmentX", 0, 2000);
        }
        function test_reduced_motion_keeps_the_gesture() {
            theme.reducedMotion = true;
            const touch = begin(grip(), 0, -120);
            verify(surface.dragging);
            compare(surface.dragY, 0);
            release(touch);
            compare(state.page, "");
        }
        function test_motion_disabled_still_dismisses() {
            theme.motionEnabled = false;
            const touch = begin(grip(), 0, -120);
            compare(surface.dragY, 0);
            release(touch);
            compare(state.page, "");
        }
        function test_rotation_cancels_pending_dismissal() {
            const touch = begin(grip(), 0, -120);
            root.width = 800;
            root.height = 1000;
            wait(30);
            release(touch);
            compare(state.page, "controls");
            tryCompare(surface, "dragY", 0);
        }
        function test_busy_window_operation_cannot_be_dismissed() {
            state.openPage("windows");
            state.busy = true;
            wait(100);
            verify(surface.operationBusy);
            const touch = begin(grip(), 0, 120);
            release(touch);
            compare(state.page, "windows");
            keyClick(Qt.Key_Escape);
            compare(state.page, "windows");
        }
        function test_escape_steps_back_from_a_sub_page_before_closing() {
            state.openPage("tips");
            wait(50);
            surface.forceActiveFocus();
            keyClick(Qt.Key_Escape);
            compare(state.page, "controls", "the first Esc returns to the control center");
            surface.forceActiveFocus();
            keyClick(Qt.Key_Escape);
            compare(state.page, "", "the next one closes the sheet");
            state.openPage("motion");
            wait(50);
            surface.forceActiveFocus();
            keyClick(Qt.Key_Escape);
            compare(state.page, "appearance");
        }
        function test_busy_close_says_why_it_waits() {
            state.openPage("windows");
            state.busy = true;
            wait(50);
            surface.forceActiveFocus();
            keyClick(Qt.Key_Escape);
            compare(state.page, "windows");
            const message = findChild(surface, "sheetStatusMessage");
            compare(message.text, "작업이 끝나면 닫을 수 있습니다");
            verify(message.visible);
            mouseClick(findChild(surface, "sheetBackdrop"), 5, 5);
            compare(state.page, "windows", "a backdrop tap waits too");
            state.busy = false;
            compare(message.text, "", "the explanation leaves with the operation");
            keyClick(Qt.Key_Escape);
            compare(state.page, "");
        }
        function test_going_back_returns_focus_to_the_control_that_opened_the_sub_page() {
            const loader = findChild(surface, "sheetPage");
            const make = () => Qt.createQmlObject('import QtQuick; Item { objectName: "openTipsRow"; activeFocusOnTab: true; width: 10; height: 10 }', loader.item);
            // The stub control center has no rows: give each built page the same one.
            const rebuild = () => { if (loader.itemPage === "controls" && !findChild(loader.item, "openTipsRow")) make(); };
            loader.loaded.connect(rebuild);
            make().forceActiveFocus(Qt.TabFocusReason);
            compare(surface.focusOrigins.controls.name, "openTipsRow");
            state.openPage("tips");
            wait(50);
            surface.forceActiveFocus();
            keyClick(Qt.Key_Escape);
            compare(state.page, "controls");
            tryVerify(() => { const row = findChild(loader.item, "openTipsRow"); return !!row && row.activeFocus; },
                      1000, "focus is back on the row that opened the guide");
            loader.loaded.disconnect(rebuild);
        }
        function test_disabling_gestures_cancels_drag_but_keeps_close_button() {
            const touch = begin(grip(), 0, -120);
            theme.touchGesturesEnabled = false;
            release(touch);
            compare(state.page, "controls");
            const close = findChild(surface, "sheetCloseButton");
            verify(close.width >= 48 && close.height >= 48);
            mouseClick(close);
            compare(state.page, "");
        }
        function test_sideways_handle_drag_is_not_a_close_tap() {
            const touch = begin(grip(), 36, 0);
            release(touch);
            compare(state.page, "controls");
        }
        function test_operation_becoming_busy_cancels_a_pending_dismissal() {
            state.openPage("windows");
            wait(100);
            const touch = begin(grip(), 0, 120);
            verify(surface.dragging);
            state.busy = true;
            release(touch);
            compare(state.page, "windows");
            tryCompare(surface, "dragY", 0);
        }
        function test_page_change_cancels_the_old_gesture() {
            const touch = begin(grip(), 0, -120);
            state.openPage("tips");
            release(touch);
            compare(state.page, "tips");
            tryCompare(surface, "dragY", 0);
        }
        function test_keyboard_and_grip_tap_alternatives() {
            mouseClick(grip());
            compare(state.page, "");
            state.openPage("tips");
            surface.forceActiveFocus();
            keyClick(Qt.Key_Left, Qt.AltModifier);
            compare(state.page, "controls");
            keyClick(Qt.Key_Escape);
            compare(state.page, "");
        }
        function test_page_slide_comes_from_the_side_of_the_new_page() {
            state.openPage("controls");
            tryCompare(surface, "settled", true, 2000);
            wait(400);
            state.openPage("notifications");
            verify(surface.pageOffset > 0, "a sub page slides in from the right: " + surface.pageOffset);
            wait(400);
            state.openPage("controls");
            verify(surface.pageOffset < 0, "returning slides in from the left: " + surface.pageOffset);
            wait(400);
        }
        function test_interrupted_page_entry_keeps_the_current_pose() {
            theme.durationLimit = 1200;
            state.openPage("controls");
            tryCompare(surface, "settled", true, 2000);
            state.openPage("tips");
            tryVerify(() => surface.pageOffset > 0 && surface.pageOffset < 20, 2000);
            const offset = surface.pageOffset;
            const scale = surface.pageScale;
            const origin = surface.navigationDirection;
            state.openPage("controls");
            compare(surface.navigationDirection, origin, "the painted scale origin stays anchored");
            fuzzyCompare(surface.pageOffset, offset, 0.1);
            fuzzyCompare(surface.pageScale, scale, 0.001);
            tryCompare(surface, "pageOffset", 0, 3000);
            compare(surface.pageScale, 1);
        }
        function test_new_page_grows_into_place_as_it_slides() {
            theme.durationLimit = 1200;
            state.openPage("controls");
            tryCompare(surface, "settled", true, 2000);
            wait(400);
            for (const page of ["tips", "controls"]) {
                state.openPage(page);
                fuzzyCompare(surface.pageScale, 0.96, 0.0001);
                tryVerify(() => surface.pageScale > 0.96 && surface.pageScale < 1, 2000);
                tryCompare(surface, "pageOffset", 0, 3000);
                compare(surface.pageScale, 1);
            }
            theme.reducedMotion = true;
            state.openPage("notifications");
            compare(surface.pageOffset, 0);
            compare(surface.pageScale, 1, "reduced motion keeps the page at rest");
        }
        function test_held_shadow_stretches_until_the_resize_ends() {
            const fixture = createTemporaryObject(shadowFixture, root);
            const shadow = findChild(fixture, "fixtureShadow");
            tryVerify(() => findChild(shadow, "shadowRaster") !== null);
            const raster = findChild(shadow, "shadowRaster");
            compare(raster.rasterSize.width, shadow.width);
            const painted = raster.rasterSize.width;
            shadow.holdRaster = true;
            for (let width = 202; width <= 216; width += 2) fixture.width = width;
            compare(raster.rasterSize.width, painted, "small steps reuse the cached raster");
            fuzzyCompare(raster.width * shadow.width / painted, shadow.width, 0.001);
            fixture.width = 320;
            compare(raster.rasterSize.width, painted, "large drift also reuses the held raster");
            fixture.width = 330;
            shadow.cornerRadius = 24;
            compare(raster.rasterSize.width, painted);
            compare(raster.rasterRadius, 16, "radius changes do not rerasterize a held shadow");
            shadow.holdRaster = false;
            compare(raster.rasterSize.width, shadow.width, "the final size is painted once the hold ends");
            compare(raster.rasterRadius, 24);
        }
        function test_window_pairing_step_has_its_own_title() {
            state.openPage("windows");
            tryCompare(surface, "settled", true, 2000);
            const title = () => findChild(surface, "sheetTitle").text;
            compare(title(), "열린 창");
            findChild(surface, "sheetPage").item.choosingPair = true;
            compare(title(), "두 창 나란히");
            findChild(surface, "sheetPage").item.choosingPair = false;
            compare(title(), "열린 창");
            state.openPage("controls");
            wait(300);
        }
        function test_motion_studio_has_its_own_back_destination() {
            state.openPage("motion");
            waitForRendering(surface);
            verify(surface.wide && surface.quick);
            surface.forceActiveFocus();
            keyClick(Qt.Key_Left, Qt.AltModifier);
            compare(state.page, "appearance");
            surface.goBack();
            compare(state.page, "controls");
        }
        function test_standalone_wallpaper_page_returns_to_weather_and_asks_for_the_chooser() {
            state.wallpaperPicks = 0;
            state.wallpaperPickerMessage = "";
            state.openPage("wallpaper");
            waitForRendering(surface);
            verify(surface.wide && surface.sub);
            compare(surface.backPage, "weather");
            compare(findChild(surface, "sheetTitle").text, "바탕화면");
            const preview = findChild(surface, "wallpaperPreview");
            verify(preview !== null);
            compare(preview.effectiveMode, "theme");
            verify(findChild(surface, "nativeWallpaperTheme").visible);
            const settings = preview.parent.parent;
            settings.pickMedia();
            compare(state.wallpaperPicks, 1);
            state.wallpaperPickerMessage = "사진 고르기 창이 없어요. 경로를 직접 넣어 주세요.";
            tryCompare(findChild(surface, "wallpaperStatus"), "text", "사진 고르기 창이 없어요. 경로를 직접 넣어 주세요.");
            state.wallpaperPickerMessage = "";
            // The weather page holds live search state; it is not built as a back preview.
            surface.beginBackPreview();
            compare(surface.previewPage, "");
            state.openPage("controls");
        }
        function closeToRest() {
            const pose = findChild(surface, "sheetMotionTransition");
            state.page = "";
            tryCompare(pose, "running", false);
            return pose;
        }
        function beginPull(page) {
            state.displayedPage = page;
            state.pullPage = page;
            state.pullProgress = 0;
            state.pullVelocity = 0;
            state.pullActive = true;
        }
        function test_backdrop_follows_the_ordinary_sheet_and_reversal() {
            theme.durationLimit = 1200;
            theme.motionOverrides = {sheetFactor: 2};
            const pose = closeToRest();
            const backdrop = findChild(surface, "sheetBackdropPaint");
            const rim = findChild(surface, "sheetArrivalRim");
            verify(backdrop !== null && rim !== null);
            compare(backdrop.opacity, 0);
            compare(rim.visible, false);
            state.openPage("controls");
            tryVerify(() => backdrop.opacity > 0.1 && backdrop.opacity < 0.9);
            fuzzyCompare(backdrop.opacity, surface.backdropProgress, 0.001);
            verify(rim.visible);
            const before = backdrop.opacity;
            state.page = "";
            fuzzyCompare(backdrop.opacity, before, 0.01, "reversing does not flash the backdrop");
            tryCompare(pose, "running", false, 3000);
            compare(backdrop.opacity, 0);
            compare(rim.visible, false);
            state.openPage("controls");
            tryCompare(pose, "running", false, 3000);
            compare(backdrop.opacity, 1);
            compare(rim.visible, false);
        }
        function test_backdrop_and_rim_follow_live_chip_and_preferences() {
            const pose = closeToRest();
            surface.sheetOrigin = "status";
            surface.sharedSourceRect = Qt.rect(850, 6, 130, 32);
            surface.sharedSourceRadius = 16;
            beginPull("controls");
            const backdrop = findChild(surface, "sheetBackdropPaint");
            const rim = findChild(surface, "sheetArrivalRim");
            for (const progress of [0.2, 0.6, 0.35]) {
                state.pullProgress = progress;
                fuzzyCompare(backdrop.opacity, progress, 0.001);
                verify(rim.visible);
            }
            const bounds = snapshotBounds();
            theme.highContrast = true;
            compare(rim.visible, false);
            theme.highContrast = false;
            theme.graphicsQuality = "simple";
            compare(rim.visible, false);
            theme.graphicsQuality = "balanced";
            theme.glossStrength = 0;
            compare(rim.visible, false);
            theme.glossStrength = 60;
            compare(rim.visible, true);
            compare(surface.panelBounds, bounds);
            state.pullActive = false;
            state.openPage("controls");
            theme.reducedMotion = true;
            tryCompare(pose, "running", false);
            compare(backdrop.opacity, 1);
            compare(rim.visible, false);
            theme.motionEnabled = false;
            state.page = "";
            compare(backdrop.opacity, 0);
        }
        function test_control_center_drops_from_the_top_by_a_clear_distance() {
            verify(surface.fromTop);
            verify(surface.topDrop >= 72 && surface.topDrop <= 120, "drop " + surface.topDrop);
            const pose = findChild(surface, "sheetMotionTransition");
            compare(pose.entryY, -surface.topDrop);
            compare(pose.exitY, -surface.topDrop);
            theme.durationLimit = 1200;
            pose.replay();
            wait(30);
            verify(surface.motionOffset < -surface.topDrop / 3, "enters from above: " + surface.motionOffset);
            tryCompare(pose, "running", false);
            compare(surface.motionOffset, 0);
            theme.reducedMotion = true;
            compare(surface.topDrop, 0, "reduced motion keeps the sheet in place");
        }
        // The top-right chip's pull drives the control center with the finger.
        function snapshotBounds() {
            const b = surface.panelBounds;
            return Qt.rect(b.x, b.y, b.width, b.height);
        }
        function test_chip_geometry_and_fixed_page_layout_data() {
            return [
                {tag: "status commit", page: "controls", origin: "status", rect: Qt.rect(854, 6, 132, 32), commit: true},
                {tag: "lead cancel", page: "windows", origin: "lead", rect: Qt.rect(12, 4, 104, 30), commit: false}
            ];
        }
        function test_chip_geometry_and_fixed_page_layout(data) {
            const pose = closeToRest();
            surface.sheetOrigin = data.origin;
            surface.sharedSourceRect = data.rect;
            surface.sharedSourceRadius = 13;
            beginPull(data.page);
            verify(surface.chipMorph);
            compare(surface.panelBounds, data.rect);
            compare(surface.panelRadius, 13);
            const page = findChild(surface, "sheetPage");
            wait(30);
            const pageSize = Qt.size(page.width, page.height);
            state.pullProgress = 1;
            const target = snapshotBounds();
            const radius = surface.panelRadius;
            for (const p of [0.2, 0.65, 0.35]) {
                state.pullProgress = p;
                for (const field of ["x", "y", "width", "height"])
                    fuzzyCompare(surface.panelBounds[field], data.rect[field] + (target[field] - data.rect[field]) * p, 0.01);
                fuzzyCompare(surface.panelRadius, 13 + (radius - 13) * p, 0.01);
                compare(Qt.size(page.width, page.height), pageSize);
                verify(!findChild(surface, "sheetSharedElement").visible);
            }
            const held = snapshotBounds();
            state.pullVelocity = data.commit ? 2.5 : -1.5;
            state.pullActive = false;
            if (data.commit) state.openPage(data.page);
            compare(surface.panelBounds, held);
            compare(pose.releaseVelocity, state.pullVelocity);
            tryCompare(pose, "running", false, 3000);
            compare(surface.panelBounds, data.commit ? target : data.rect);
        }

        function test_chip_release_rebound_data() {
            return [{tag: "marshmallow"}, {tag: "overpull"}, {tag: "smooth"}, {tag: "reduced"}, {tag: "tap"}];
        }
        function test_chip_release_rebound(data) {
            theme.durationLimit = 500;
            theme.reducedMotion = data.tag === "reduced";
            if (data.tag === "smooth") theme.motionOverrides = {curve: "smooth"};
            const pose = closeToRest();
            surface.sheetOrigin = "status";
            surface.sharedSourceRect = Qt.rect(850, 8, 130, 32);
            if (data.tag !== "tap") {
                beginPull("controls");
                state.pullProgress = data.tag === "overpull" ? 1.12 : 0.6;
                state.pullVelocity = 2;
                if (data.tag === "overpull") fuzzyCompare(surface.chipOvershoot, 0.12, 0.001);
                state.pullActive = false;
            }
            state.openPage("controls");
            let peakY = surface.panelBounds.y;
            const deadline = Date.now() + 2000;
            do {
                wait(5);
                peakY = Math.max(peakY, surface.panelBounds.y);
            } while (pose.running && Date.now() < deadline);
            verify(!pose.running);
            const displacement = peakY - surface.panelBounds.y;
            if (data.tag === "smooth" || data.tag === "reduced") compare(displacement, 0);
            else verify(displacement > 0.1, "panel displacement beyond target = " + displacement);
            compare(surface.chipOvershoot, 0);
        }
        function test_chip_tap_and_reduced_motion() {
            const pose = closeToRest();
            surface.sheetOrigin = "status";
            surface.sharedSourceRect = Qt.rect(850, 5, 130, 32);
            surface.sharedSourceRadius = 16;
            state.openPage("controls");
            compare(surface.panelBounds, surface.sharedSourceRect);
            tryCompare(pose, "running", false, 3000);
            const target = snapshotBounds();
            theme.reducedMotion = true;
            verify(!surface.chipMorph);
            compare(surface.panelBounds, target);
            theme.motionEnabled = false;
            closeToRest();
            state.openPage("controls");
            compare(surface.panelBounds, target);
            verify(!surface.presentationAnimating);
        }
        function test_status_pull_tracks_the_sheet_live() {
            const pose = closeToRest();
            fuzzyCompare(surface.motionOffset, -surface.topDrop, 0.5);
            beginPull("controls");
            verify(pose.tracking);
            fuzzyCompare(surface.motionOffset, -surface.topDrop, 0.5, "the pull starts at the top edge");
            let last = surface.motionOffset;
            for (const progress of [0.2, 0.4, 0.6]) {
                state.pullProgress = progress;
                verify(surface.motionOffset > last, "the sheet follows the finger down");
                fuzzyCompare(surface.motionOffset, -surface.topDrop * (1 - progress), 0.5);
                last = surface.motionOffset;
            }
            verify(surface.transitionFade > 0 && surface.transitionFade <= 1);
            verify(!pose.running, "no timed animation runs while the finger holds the sheet");
            // Commit: active ends first, then the page opens from the tracked pose.
            state.pullVelocity = 2;
            state.pullActive = false;
            state.page = "controls";
            fuzzyCompare(surface.motionOffset, last, 0.5, "release does not jump");
            verify(pose.running);
            wait(20);
            verify(surface.motionOffset >= last - 0.5, "the release keeps moving down: " + surface.motionOffset);
            tryCompare(pose, "running", false, 3000);
            compare(surface.motionOffset, 0);
            compare(pose.reveal, 1);
        }
        function test_cancelled_pull_springs_back_up() {
            const pose = closeToRest();
            beginPull("controls");
            state.pullProgress = 0.5;
            const held = surface.motionOffset;
            fuzzyCompare(held, -surface.topDrop / 2, 0.5);
            state.pullVelocity = -1;
            state.pullActive = false;
            fuzzyCompare(surface.motionOffset, held, 0.5, "cancel starts from the tracked pose");
            verify(surface.presentationAnimating, "the overlay stays while the sheet returns");
            tryCompare(pose, "running", false, 3000);
            fuzzyCompare(surface.motionOffset, -surface.topDrop, 0.5);
            compare(pose.reveal, 0);
            compare(state.page, "");
        }
        function test_lead_pull_tracks_the_windows_sheet_from_the_top() {
            closeToRest();
            surface.sheetOrigin = "lead";
            beginPull("windows");
            verify(surface.leading && surface.fromTop);
            state.pullProgress = 0.5;
            fuzzyCompare(surface.motionOffset, -surface.topDrop / 2, 0.5);
            state.pullActive = false;
            state.openPage("windows");
            tryCompare(findChild(surface, "sheetMotionTransition"), "running", false, 3000);
            compare(surface.motionOffset, 0);
            surface.sheetOrigin = "";
        }
        function test_custom_entry_and_exit_use_the_requested_axes() {
            theme.durationLimit = 1200;
            theme.motionOverrides = {entryStyle: "slide", exitStyle: "fade"};
            const pose = findChild(surface, "sheetMotionTransition");
            pose.replay();
            wait(35);
            verify(surface.motionOffsetX > 0);
            // The control center hangs from the top: whatever the recipe's
            // style, it also drops from above and lifts back up.
            verify(surface.motionOffset < 0);
            const x = surface.motionOffsetX;
            state.page = "";
            fuzzyCompare(surface.motionOffsetX, x, 0.01, "closing keeps the actual current position");
            tryCompare(pose, "running", false);
            fuzzyCompare(surface.motionOffsetX, 0, 0.001);
            fuzzyCompare(surface.motionOffset, -surface.topDrop, 0.001);
        }
        function test_midflight_direction_reversal_preserves_the_sheet_pose() {
            theme.durationLimit = 1200;
            theme.motionOverrides = {entryStyle: "slide", exitStyle: "sink", sheetFactor: 2};
            const pose = findChild(surface, "sheetMotionTransition");
            pose.replay();
            wait(45);
            verify(pose.poseX > 0);
            let previous = [pose.poseX, pose.poseY, pose.poseScale, pose.fadeAmount];
            state.page = "";
            fuzzyCompare(pose.poseX, previous[0], 0.01);
            fuzzyCompare(pose.poseY, previous[1], 0.01);
            fuzzyCompare(pose.poseScale, previous[2], 0.001);
            fuzzyCompare(pose.fadeAmount, previous[3], 0.001);
            wait(50);
            verify(pose.poseY < 0, "the top sheet starts moving toward its exit");
            previous = [pose.poseX, pose.poseY, pose.poseScale, pose.fadeAmount];
            state.page = "controls";
            fuzzyCompare(pose.poseX, previous[0], 0.01);
            fuzzyCompare(pose.poseY, previous[1], 0.01);
            fuzzyCompare(pose.poseScale, previous[2], 0.001);
            fuzzyCompare(pose.fadeAmount, previous[3], 0.001);
            tryCompare(pose, "running", false);
            compare(pose.poseX, 0);
            compare(pose.poseY, 0);
            compare(pose.poseScale, 1);
            compare(state.page, "controls");
        }
        function test_sheet_ordinary_retarget_uses_same_kinetic_pose_driver() {
            theme.durationLimit = 1200;
            theme.motionOverrides = {entryStyle: "slide", exitStyle: "sink", sheetFactor: 2,
                transitionMomentum: 1, curve: "spring", damping: 0};
            const pose = findChild(surface, "sheetMotionTransition");
            pose.settle();
            state.page = "";
            tryVerify(() => pose.ordinaryPhase > 0.01 && pose.ordinaryPhase < 0.9, 1000);
            verify(pose.ordinaryVelocities()[2] < 0, "top sheet moves upward on close");
            const before = [pose.reveal, pose.poseX, pose.poseY, pose.poseScale];
            state.page = "controls";
            compare([pose.reveal, pose.poseX, pose.poseY, pose.poseScale], before);
            verify(pose.kineticActive);
            tryCompare(pose, "running", false, 2500);
            compare([pose.reveal, pose.poseX, pose.poseY, pose.poseScale], [1, 0, 0, 1]);
            compare(state.page, "controls");
        }
        function test_recipe_change_finishes_a_canceled_pull() {
            theme.durationLimit = 1200;
            const touch = begin(grip(), 0, -36);
            wait(180);
            release(touch);
            verify(Math.abs(surface.dragY) > 0.5, "long rebound is in progress");
            theme.motionDessert = "jelly";
            wait(0);
            compare(surface.dragY, 0);
            compare(surface.dragX, 0);
            compare(state.page, "controls");
        }
        function test_reduced_motion_during_pull_does_not_commit_it() {
            const touch = begin(grip(), 0, -120);
            verify(surface.dragging);
            theme.reducedMotion = true;
            release(touch);
            compare(surface.dragY, 0);
            compare(surface.dragX, 0);
            compare(state.page, "controls");
        }
            function test_lead_origin_hangs_the_sheet_from_the_top_left() {
            state.openPage("windows");
            wait(100);
            tryVerify(() => !surface.presentationAnimating, 2000);
            const centred = surface.panelBounds;
            verify(centred.y + centred.height >= root.height - 20, "by default it rests on the bottom edge");
            verify(Math.abs(centred.x + centred.width / 2 - root.width / 2) <= 1);
            compare(surface.leading, false);
            surface.sheetOrigin = "lead";
            tryVerify(() => !surface.presentationAnimating, 2000);
            compare(surface.leading, true);
            compare(surface.fromTop, true);
            const bounds = surface.panelBounds;
            compare(bounds.x, surface.inset);
            compare(bounds.y, surface.inset);
            compare(findChild(surface, "sheetTopGrip").visible, true);
            compare(findChild(surface, "sheetBottomGrip").visible, false);
            // The pull that closes it goes up, toward where it came from.
            let touch = begin(grip(), 0, 120);
            release(touch);
            compare(state.page, "windows", "pulling down does not close a sheet hanging from the top");
            tryCompare(surface, "dragY", 0);
            touch = begin(grip(), 0, -120);
            release(touch);
            compare(state.page, "");
        }
        function test_lead_origin_leaves_full_and_quick_sheets_in_place() {
            surface.sheetOrigin = "lead";
            state.openPage("controls");
            wait(100);
            compare(surface.leading, false);
            compare(surface.panelBounds.x + surface.panelBounds.width, root.width - surface.inset, "the control center stays at the right");
            state.openPage("apps");
            wait(100);
            compare(surface.leading, false);
            compare(surface.fromTop, false);
            compare(findChild(surface, "sheetBottomGrip").visible, true);
        }
    }
}
