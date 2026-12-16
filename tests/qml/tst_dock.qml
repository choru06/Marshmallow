// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell
import "shell/app-icons" as Artwork

Item {
    id: root
    width: 800
    height: 600
    Shell.DockTestTheme { id: testTheme }
    QtObject {
        id: output
        property int width: root.width
        property int height: root.height
        property string name: "test"
    }
    Component { id: sheetOwnerComponent; QtObject { property var owner: null } }
    // Stand-in for Plasma's task model (window-state/ActiveWindowMonitor.qml).
    Shell.DockTestTasks { id: tasks }
    Component {
        id: dockComponent
        Shell.DockFixture { anchors.fill: parent; theme: testTheme; targetScreen: output }
    }
    Component {
        id: acrylicComponent
        Item {
            width: 800; height: 600
            property alias config: nativeTheme
            property alias scene: nativeScene
            Shell.Config { id: nativeTheme }
            Shell.DockFixture { id: nativeScene; anchors.fill: parent; theme: nativeTheme; targetScreen: output }
        }
    }
    TestCase {
        name: "TabletDock"
        when: windowShown
        function test_native_blur_changes_actual_dock_fill_and_disconnect_restores_opaque() {
            const host = createTemporaryObject(acrylicComponent, root);
            verify(host !== null);
            host.config.applyOptions(host.config.normalized({material: "glass", animationsEnabled: false}));
            const body = findChild(host, "dockBody");
            compare(body.color.a, 1);
            host.scene.blurAvailable = true;
            fuzzyCompare(body.color.a, 0.82, 0.005);
            compare(body.glassEdge, true);
            host.scene.blurAvailable = false;
            compare(body.color.a, 1);
            compare(body.glassEdge, false);
            host.scene.blurAvailable = true;
            host.config.applyOptions(host.config.normalized({material: "milk", animationsEnabled: false}));
            compare(body.color.a, 1);
            compare(body.glassEdge, false);
        }
        property var scene: null
        function init() {
            failOnWarning(/.?/);
            root.width = 800;
            root.height = 600;
            testTheme.motionEnabled = true;
            testTheme.reducedMotion = false;
            testTheme.glossStrength = 60;
            testTheme.highContrast = false;
            testTheme.graphicsQuality = "balanced";
            testTheme.touchGesturesEnabled = true;
            testTheme.reachHand = "off";
            testTheme.dockAutoHide = true;
            testTheme.motionBase = "house";
            testTheme.motionDessert = "marshmallow";
            testTheme.motionOverrides = {};
            testTheme.durationLimit = 80;
            scene = createTemporaryObject(dockComponent, root);
            verify(scene !== null);
            const entries = [];
            for (let i = 0; i < 10; ++i)
                entries.push({entry: {id: "test.app" + i, name: "테스트 앱 " + i}, pinned: i < 8, running: ""});
            scene.pinnedEntries = entries;
            scene.revealDock(false, true);
            wait(120);
        }
        function cleanup() {
            mouseMove(root, root.width / 2, 10);
            Artwork.AppIcons.entries = {};
            Artwork.AppIcons.exactEntries = {};
            tasks.standalone = false;
            tasks.exactAppIds = false;
            tasks.appIds = [];
            tasks.appCounts = {};
            tasks.attentionIds = [];
            tasks.activated = [];
            tasks.closed = [];
            tasks.lastRect = null;
            tasks.activationOwner = null;
            tasks.activationOutput = "";
            tasks.cards = [];
            tasks.cardActions = [];
            ++tasks.windowRevision;
            tasks.anchorCalls = [];
            tasks.actionOrder = [];
            if (scene) scene.destroy();
            scene = null;
            wait(0);
        }
        function part(name) {
            const result = findChild(scene, name);
            verify(result !== null, name + " exists");
            return result;
        }
        function begin(item, dx, dy) {
            const p = item.mapToItem(root, item.width / 2, item.height / 2);
            const finger = touchEvent(root);
            finger.press(0, root, p.x, p.y).commit();
            wait(20);
            for (let i = 1; i <= 4; ++i) {
                finger.move(0, root, p.x + dx * i / 4, p.y + dy * i / 4).commit();
                wait(20);
            }
            return {finger: finger, x: p.x + dx, y: p.y + dy};
        }
        function release(touch) {
            touch.finger.release(0, root, touch.x, touch.y).commit();
            wait(0);
        }
        function test_shared_source_is_captured_before_dock_hides() {
            testTheme.motionOverrides = {sheetSharedElement: 1};
            const app = part("dockApps");
            const topLeft = app.mapToItem(root, 0, 0);
            mouseClick(app);
            compare(scene.page, "apps");
            verify(scene.sheetSourceRect.width > 0 && scene.sheetSourceRect.height > 0);
            fuzzyCompare(scene.sheetSourceRect.x, topLeft.x, 2);
            fuzzyCompare(scene.sheetSourceRect.y, topLeft.y, 2);
            compare(scene.sheetSourceRadius, app.curve);
            scene.closeSheet();
            scene.openPage("controls");
            compare(scene.sheetSourceRect.width, 0, "keyboard/IPC has no stale dock origin");
        }
        function test_actual_dock_gpu_glass_is_opt_in_and_safe_on_software() {
            const body=part("dockBody");
            compare(body.glassStrength,0);
            testTheme.motionOverrides={surfaceGlass:1};
            compare(body.glassStrength,1);
            scene.dockBlurAvailable=true;
            compare(body.gpuGlassSurface,false);
            compare(findChild(body,"surfaceGlassShader").active,false);
            compare(findChild(body,"surfaceGlassShader").item,null);
            testTheme.reducedMotion=true;
            compare(body.glassStrength,0);
        }
        function test_actual_dock_gpu_trail_has_software_fallback() {
            const shadow=part("dockGestureShadow"),pad=shadow.padding;
            testTheme.motionOverrides={surfaceMotionBlur:1};
            compare(shadow.motionBlurStrength,1);
            compare(shadow.gpuTrailAvailable,false);
            compare(part("surfaceMotionBlurShader").active,false);
            const touch=begin(part("dockApps"),0,-40);
            compare(shadow.trailVector,[0,0]);
            compare(shadow.padding,pad);
            release(touch);
            testTheme.reducedMotion=true;
            compare(shadow.motionBlurStrength,0);
        }
        function test_gesture_shadow_keeps_dock_padding_and_input_stable() {
            testTheme.motionOverrides = {gestureElevation: 1};
            const shadow = part("dockGestureShadow");
            const padding = shadow.padding;
            const touch = begin(part("dockApps"), 0, -40);
            verify(shadow.depth > 1);
            compare(shadow.padding, padding);
            testTheme.reducedMotion = true;
            compare(shadow.depth, 1);
            release(touch);
        }
        function test_opening_a_page_retires_the_first_start_hint() {
            testTheme.startHintShown = false;
            scene.islandNotice = "처음이라면 여기서 시작하세요";
            scene.firstNoticeTimer.restart();
            scene.openPage("controls");
            compare(scene.islandNotice, "");
            compare(scene.firstNoticeTimer.running, false);
            compare(testTheme.startHintShown, true, "the hint is remembered and never returns on a later start");
            scene.page = "";
            scene.islandNotice = "화면을 저장했습니다";
            scene.openPage("apps");
            compare(scene.islandNotice, "화면을 저장했습니다", "other notices keep their own timing");
        }
        function test_compact_and_wide_layouts_keep_controls_inside_the_dock() {
            for (const width of [360, 800]) {
                root.width = width;
                wait(40);
                const dock = part("dock");
                const body = part("dockBody");
                verify(dock.width <= root.width, "window fits the output");
                for (const name of ["dockApps", "dockHome", "dockWindows", "pinnedScroll"]) {
                    const item = part(name);
                    const p = item.mapToItem(body, 0, 0);
                    verify(p.x >= 0 && p.x + item.width <= body.width + 1, name + " stays inside");
                    verify(item.width >= 48 && item.height >= 48, name + " retains its touch target");
                }
            }
        }
        function test_reach_controls_button_preserves_dock_targets_and_opens_on_tap() {
            const button = part("dockReachControls");
            verify(!button.visible);
            testTheme.reachHand = "left";
            for (const width of [360, 480, 800]) {
                root.width = width;
                wait(100);
                compare(button.visible, width >= 480);
                const body = part("dockBody");
                for (const name of ["dockApps", "dockHome", "dockWindows", "pinnedScroll", "dockReachControls"]) {
                    const item = part(name);
                    if (!item.visible) continue;
                    const p = item.mapToItem(body, 0, 0);
                    verify(p.x >= -1 && p.x + item.width <= body.width + 1, name + " stays inside");
                    verify(item.width >= 48 && item.height >= 48);
                }
            }
            mouseClick(button);
            tryCompare(scene, "page", "controls");
        }
        function test_compact_long_app_menu_fits_and_keeps_48px_actions() {
            root.width = 360;
            const entries = scene.pinnedEntries.slice();
            entries[0] = {entry: {id: "test.app0", name: "아주 긴 애플리케이션 이름으로 메뉴가 화면 밖으로 나가지 않는지 확인합니다"}, pinned: true, running: ""};
            scene.pinnedEntries = entries;
            wait(40);
            part("pinned-test.app0").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Menu);
            const bubble = part("bubble");
            tryCompare(bubble, "visible", true);
            const dock = part("dock");
            verify(bubble.x >= 0 && bubble.x + bubble.width <= dock.width, "long title fits horizontally");
            verify(bubble.y >= 0 && bubble.y + bubble.height <= dock.height, "menu fits vertically");
            for (let i = 0; i < 2; ++i) {
                const action = part("dockMenuChoice-" + i);
                verify(action.height >= 48 && action.width >= 48);
                const p = action.mapToItem(bubble, 0, 0);
                verify(p.x >= 0 && p.x + action.width <= bubble.width, "action stays inside menu");
            }
        }
        function test_pinned_row_scroll_does_not_launch_or_open_apps() {
            root.width = 360;
            wait(40);
            const scroll = part("pinnedScroll");
            verify(scroll.contentWidth > scroll.width);
            const touch = begin(scroll, -100, 0);
            release(touch);
            verify(scroll.contentX > 10);
            compare(scene.page, "");
            compare(scene.launches, 0);
        }
        function test_resting_on_a_pinned_icon_holds_the_row_and_the_icon_follows() {
            root.width = 360;
            wait(40);
            const scroll = part("pinnedScroll");
            verify(scroll.contentWidth > scroll.width);
            const button = part("pinned-test.app0");
            const pull = findChild(button, "pressPointerPull");
            verify(pull !== null);
            const p = button.mapToItem(root, button.width / 2, button.height / 2);
            const finger = touchEvent(root);
            finger.press(0, root, p.x, p.y).commit();
            compare(scroll.interactionLocks, 1);
            compare(scroll.interactive, true, "a drag that starts at once would still scroll");
            tryCompare(scroll, "interactive", false, 400);
            for (let i = 1; i <= 5; ++i) {
                finger.move(0, root, p.x + i * 16, p.y).commit();
                wait(16);
            }
            compare(scroll.contentX, 0, "the row stays still under a resting finger");
            compare(scroll.interactionLocks, 1, "still held after sliding off the icon");
            verify(pull.offset.x > 0 && pull.offset.x <= 6, "the icon leans after the finger: " + pull.offset.x);
            finger.release(0, root, p.x + 80, p.y).commit();
            tryCompare(scroll, "interactionLocks", 0);
            compare(scroll.interactive, true);
            compare(scene.launches, 0, "letting go elsewhere launches nothing");
            tryVerify(() => pull.offset.x === 0);
            // The same row still scrolls with a drag that starts at once.
            const touch = begin(scroll, -100, 0);
            release(touch);
            verify(scroll.contentX > 10);
            compare(scroll.interactionLocks, 0);
        }
        function test_every_dock_control_leans_after_a_held_pointer() {
            for (const name of ["dockApps", "dockHome", "dockWindows"]) {
                const button = part(name);
                const pull = findChild(button, "pressPointerPull");
                verify(pull !== null, name);
                mousePress(button, button.width / 2, button.height / 2);
                mouseMove(button, button.width / 2 + 30, button.height / 2 - 6, 20);
                tryVerify(() => pull.offset.x > 0 && pull.offset.x <= 6 && pull.offset.y < 0, 1000, name);
                mouseRelease(button, button.width / 2 + 30, button.height / 2 - 6);
                tryVerify(() => pull.offset.x === 0 && pull.offset.y === 0, 2000, name);
            }
            // The menu's choices too.
            const pinned = part("pinned-test.app0");
            mouseClick(pinned, pinned.width / 2, pinned.height / 2, Qt.RightButton);
            const choice = part("dockMenuChoice-0");
            tryVerify(() => choice.width > 0 && choice.visible);
            wait(150);
            const pull = findChild(choice, "dockMenuChoicePull");
            verify(pull !== null);
            mousePress(choice, choice.width / 2, choice.height / 2);
            mouseMove(choice, choice.width / 2 + 30, choice.height / 2, 20);
            tryVerify(() => pull.offset.x > 0 && pull.offset.x <= 6);
            // Released away from the choice: nothing is chosen.
            mouseRelease(choice, choice.width / 2 + 30, choice.height / 2 + 80);
            compare(scene.launches, 0);
        }
        function test_upward_swipe_opens_apps_only_after_release_and_is_not_clipped() {
            const touch = begin(part("dockApps"), 0, -90);
            verify(part("dockSwipe").active);
            compare(scene.page, "");
            verify(part("dockBody").y >= 0, "the drag has window headroom");
            release(touch);
            compare(scene.page, "apps");
            compare(scene.launches, 0);
        }
        function test_custom_dock_swipe_mapping_and_cancel_on_change() {
            testTheme.motionOverrides = {dockSwipeUpAction: "windows"};
            testTheme.reducedMotion = true;
            let touch = begin(part("dockApps"), 0, -90);
            verify(part("dockSwipe").active);
            compare(scene.page, "");
            testTheme.motionOverrides = {dockSwipeUpAction: "controls"};
            release(touch);
            compare(scene.page, "", "a setting change cancels the original gesture");
            touch = begin(part("dockApps"), 0, -90);
            release(touch);
            compare(scene.page, "controls", "mapping works with reduced motion");
            scene.closeSheet();
            scene.revealDock(false, true);
            wait(120);
            testTheme.motionOverrides = {dockSwipeUpAction: "none", dockSwipeDownAction: "windows"};
            touch = begin(part("dockApps"), 0, -90);
            release(touch);
            compare(scene.page, "");
            compare(scene.launches, 0);
            touch = begin(part("dockApps"), 0, 44);
            wait(180);
            release(touch);
            compare(scene.page, "windows");
        }
        function test_workspace_swipe_is_capability_gated_and_release_only() {
            testTheme.motionOverrides={dockSwipeUpAction:"workspaceNext",dockSwipeDownAction:"workspacePrevious"};
            testTheme.reducedMotion=true;
            let touch=begin(part("dockApps"),0,-90);
            compare(scene.lastAction,"");
            release(touch);
            compare(scene.lastAction,"");
            verify(scene.dockShown);
            scene.shortcuts=["Switch to Next Desktop","Switch to Previous Desktop"];
            touch=begin(part("dockApps"),0,-90);
            compare(scene.lastAction,"");
            release(touch);
            compare(scene.lastAction,"shortcut");
            compare(scene.lastArgument,"Switch to Next Desktop");
            compare(scene.page,"");
            scene.revealDock(false,true);
            wait(120);
            scene.lastAction="";
            touch=begin(part("dockApps"),0,44);
            wait(180);
            release(touch);
            compare(scene.lastAction,"shortcut");
            compare(scene.lastArgument,"Switch to Previous Desktop");
            scene.revealDock(false,true);
            wait(120);
            scene.lastAction="";
            scene.actionQueue=[["volume","50"]];
            touch=begin(part("dockApps"),0,-90);
            release(touch);
            compare(scene.lastAction,"");
        }
        function test_held_short_pull_returns_without_action() {
            const touch = begin(part("dockApps"), 0, -32);
            wait(180);
            release(touch);
            compare(scene.page, "");
            compare(scene.launches, 0);
            tryCompare(part("dock"), "swipeOffset", 0);
        }
        function test_disabling_gestures_cancels_an_active_drag() {
            const touch = begin(part("dockApps"), 0, -90);
            testTheme.touchGesturesEnabled = false;
            release(touch);
            compare(scene.page, "");
            mouseClick(part("dockApps"));
            compare(scene.page, "apps", "button remains available");
        }
        function test_reduced_motion_keeps_swipe_without_translation() {
            testTheme.reducedMotion = true;
            const touch = begin(part("dockApps"), 0, -90);
            compare(part("dock").swipeOffset, 0);
            release(touch);
            compare(scene.page, "apps");
        }
        function test_edge_grip_reveals_on_release_from_a_thin_swipe_strip() {
            scene.dismissDock();
            wait(120);
            const grip = part("edgeArea");
            compare(grip.height, 20, "with gestures on the grip only covers the last pixels");
            const pill = findChild(grip, "dockEdgePill");
            verify(pill !== null);
            compare(pill.y + pill.height, grip.height - 5, "the pill sits just above the bottom edge");
            const touch = begin(grip, 0, -48);
            compare(scene.dockRequested, false);
            release(touch);
            compare(scene.dockRequested, true);
            compare(scene.page, "");
            compare(grip.width, 0, "edge overlay relinquishes input once dock is visible");
        }
        function test_recipe_change_cancels_edge_swipe_without_opening() {
            scene.dismissDock();
            wait(120);
            const grip = part("edgeArea");
            const touch = begin(grip, 0, -48);
            verify(part("dock").reveal > 0);
            testTheme.motionOverrides = {dockGestureResistance: 1.5};
            release(touch);
            wait(100);
            compare(scene.dockRequested, false);
            compare(scene.page, "");
            tryCompare(part("dock"), "reveal", 0);
            const next = begin(grip, 0, -48);
            release(next);
            compare(scene.dockRequested, true);
        }
        function test_edge_short_pull_stays_hidden_after_release() {
            scene.dismissDock();
            wait(120);
            const touch = begin(part("edgeArea"), 0, -20);
            wait(180);
            release(touch);
            wait(100);
            compare(scene.dockRequested, false, "canceled touch must not synthesize a hover reveal");
        }
        // A tap on an app's bottom controls must reach the app: with touch
        // gestures on, only an upward swipe brings the dock.
        function test_edge_touch_tap_never_reveals_with_gestures_on() {
            scene.dismissDock();
            wait(120);
            const grip = part("edgeArea");
            verify(grip.width > 0);
            const p = grip.mapToItem(root, grip.width / 2, grip.height / 2);
            const tap = touchEvent(root);
            tap.press(0, root, p.x, p.y).commit();
            wait(40);
            tap.release(0, root, p.x, p.y).commit();
            wait(250);
            compare(scene.dockRequested, false, "a touch tap does not pop the dock up");
            compare(part("dockBody").visible, false);
            mouseClick(grip, grip.width / 2, grip.height / 2);
            compare(scene.dockRequested, true, "a mouse click on the grip still reveals it");
            compare(scene.dockTouch, false);
        }
        function test_floating_chip_outer_insets() {
            for (const width of [80, 132, 214]) {
                for (const leading of [true, false]) {
                    const box = scene.floatingChipGeometry(leading, width, 22);
                    compare(box.y, 8);
                    compare(leading ? box.x : box.windowWidth - box.x - width, box.y);
                }
            }
        }
        function test_edge_release_rebound_data() {
            return [{tag: "marshmallow"}, {tag: "smooth"}, {tag: "reduced"}, {tag: "overpull"}];
        }
        function test_edge_release_rebound(data) {
            testTheme.durationLimit = 500;
            testTheme.reducedMotion = data.tag === "reduced";
            if (data.tag === "smooth") testTheme.motionOverrides = {curve: "smooth"};
            scene.dismissDock();
            const pose = part("dockMotionTransition");
            tryCompare(pose, "running", false);
            const touch = begin(part("edgeArea"), 0, data.tag === "overpull" ? -180 : -48);
            if (data.tag === "overpull") {
                verify(pose.poseY < 0 && pose.poseY >= -24, "held dock y = " + pose.poseY);
                verify(pose.trackVelocity > 0);
            }
            release(touch);
            verify(scene.dockRequested);
            let peak = 0;
            const deadline = Date.now() + 2000;
            do {
                peak = Math.max(peak, -pose.poseY);
                wait(5);
            } while (pose.running && Date.now() < deadline);
            verify(!pose.running);
            if (data.tag === "smooth" || data.tag === "reduced") compare(peak, 0);
            else verify(peak > 0.1, "upward travel past the resting slot = " + peak);
            compare(pose.poseY, 0);
        }
        function test_edge_swipe_reveals_the_dock_with_the_finger() {
            scene.dismissDock();
            wait(120);
            tryCompare(part("dock"), "reveal", 0);
            const grip = part("edgeArea");
            const p = grip.mapToItem(root, grip.width / 2, grip.height / 2);
            const finger = touchEvent(root);
            finger.press(0, root, p.x, p.y).commit();
            wait(20);
            let last = 0;
            for (let i = 1; i <= 4; ++i) {
                finger.move(0, root, p.x, p.y - 12 * i).commit();
                wait(20);
                const reveal = part("dock").reveal;
                const pose = part("dockMotionTransition");
                fuzzyCompare(pose.poseY, part("dock").baseHeight * (1 - reveal), 0.01);
                compare(pose.poseX, 0);
                verify(part("dockBody").scale >= 0.94 && part("dockBody").scale <= 1.04);
                fuzzyCompare(part("dockBody").scale, Math.min(1.04, pose.poseScale), 0.001);
                compare(part("dockBody").opacity, 1);
                if (i > 1) verify(reveal > last, "reveal grows with the finger: " + reveal + " > " + last);
                last = reveal;
            }
            verify(last > 0 && last < 1, "a partial pull shows a partial dock");
            verify(part("dockBody").visible);
            compare(scene.dockRequested, false, "nothing commits while the finger is down");
            finger.release(0, root, p.x, p.y - 48).commit();
            wait(0);
            compare(scene.dockRequested, true);
            tryCompare(part("dock"), "reveal", 1);
        }
        function test_edge_touch_tap_works_with_swipes_disabled() {
            testTheme.touchGesturesEnabled = false;
            scene.dismissDock();
            wait(120);
            const grip = part("edgeArea");
            compare(grip.height, 48, "without gestures touch keeps the whole grip");
            const p = grip.mapToItem(root, grip.width / 2, grip.height / 2);
            const tap = touchEvent(root);
            tap.press(0, root, p.x, p.y).commit();
            wait(40);
            compare(scene.dockRequested, false);
            tap.release(0, root, p.x, p.y).commit();
            compare(scene.dockRequested, true);
        }
        function test_slow_downward_swipe_hides_without_leaving_the_screen() {
            const touch = begin(part("dockApps"), 0, 44);
            verify(touch.y < root.height, "a downward gesture is reachable above the physical bottom");
            wait(180);
            release(touch);
            compare(scene.dockRequested, false);
            compare(scene.page, "");
        }
        function test_swipe_crosses_origin_and_uses_the_release_direction_detent() {
            testTheme.reducedMotion = true;
            const swipe = part("dockSwipe");
            const touch = begin(part("dockApps"), 0, -48);
            tryCompare(swipe, "active", true);
            wait(180);
            tryCompare(swipe, "releaseCandidate", 0);

            const originY = touch.y + 48;
            for (const distance of [-24, 0, 22, 44]) {
                touch.finger.move(0, root, touch.x, originY + distance).commit();
                wait(30);
            }
            touch.y = originY + 44;
            wait(180);
            tryCompare(swipe, "active", true);
            tryCompare(swipe, "releaseCandidate", 1);
            tryCompare(scene, "dockRequested", true);
            release(touch);
            tryCompare(scene, "dockRequested", false);
        }
        function test_rotation_cancels_a_pending_drag() {
            const touch = begin(part("dockApps"), 0, -90);
            root.width = 360;
            wait(30);
            release(touch);
            compare(scene.page, "");
            tryCompare(part("dock"), "swipeOffset", 0);
        }
        function test_dock_arrival_light_obeys_reveal_and_preferences() {
            scene.dismissDock();
            wait(120);
            const rim = part("dockArrivalRim");
            compare(rim.visible, false);
            testTheme.durationLimit = 1200;
            testTheme.motionOverrides = {dockFactor: 2};
            scene.revealDock(false, true);
            tryVerify(() => rim.visible && rim.progress > 0.1 && rim.progress < 0.9);
            const body = part("dockBody");
            compare(rim.parent, body);
            verify(rim.opacity > 0 && rim.opacity <= 0.48);
            compare(rim.width, body.width - 2);
            compare(rim.height, body.height - 2);
            compare(rim.enabled, false);
            testTheme.highContrast = true;
            compare(rim.visible, false);
            testTheme.highContrast = false;
            testTheme.graphicsQuality = "simple";
            compare(rim.visible, false);
            testTheme.graphicsQuality = "balanced";
            testTheme.glossStrength = 0;
            compare(rim.visible, false);
            testTheme.glossStrength = 60;
            testTheme.reducedMotion = true;
            compare(rim.visible, false);
            compare(body.scale, 1);
            compare(body.opacity, 1);
        }
        function test_changing_recipe_during_opening_finishes_at_rest() {
            scene.dismissDock();
            wait(120);
            testTheme.durationLimit = 1200;
            wait(25);
            scene.revealDock(false, true);
            const transition = part("dockMotionTransition");
            const reveal = findChild(transition, "motionRevealAnimation");
            verify(reveal !== null);
            compare(reveal.easing.type, part("dockMotion").easing("enter"));
            compare(reveal.duration, part("dockMotion").duration("enter"));
            wait(45);
            verify(part("dockBody").scale !== 1, "ordinary opening also scales the dock");
            verify(part("dock").reveal > 0 && part("dock").reveal < 1,
                   "opening reveal=" + part("dock").reveal + " requested=" + scene.dockRequested + " shown=" + scene.dockShown + " page=" + scene.page + " duration=" + part("dockMotion").duration("enter"));
            testTheme.motionDessert = "pudding";
            wait(0);
            compare(part("dock").reveal, 1);
            compare(part("dockBody").scale, 1);
            compare(part("dockBody").opacity, 1);
        }
        function test_disabling_motion_while_closing_hides_immediately() {
            testTheme.durationLimit = 1200;
            scene.dismissDock();
            wait(20);
            verify(part("dock").reveal > 0);
            testTheme.motionEnabled = false;
            wait(0);
            compare(part("dock").reveal, 0);
            compare(part("dockBody").visible, false);
            compare(part("dockBody").scale, 1);
        }
        function test_bouncy_dock_has_monotonic_opacity() {
            scene.dismissDock();
            wait(120);
            testTheme.durationLimit = 1200;
            testTheme.motionOverrides = {curve: "spring", elasticity: 2, damping: 0, dockFactor: 2};
            wait(25);
            scene.revealDock(false, true);
            let previousOpacity = 0;
            let overshot = false;
            for (let i = 0; i < 36; ++i) {
                wait(20);
                const body = part("dockBody");
                verify(body.opacity >= previousOpacity - 0.001, "opacity does not inherit the spring rebound");
                verify(body.opacity >= 0 && body.opacity <= 1);
                previousOpacity = body.opacity;
                overshot = overshot || part("dock").reveal > 1.001;
            }
            verify(overshot, "the spatial spring was exercised; reveal=" + part("dock").reveal + " requested=" + scene.dockRequested + " shown=" + scene.dockShown + " duration=" + part("dockMotion").duration("enter"));
            compare(part("dockBody").opacity, 1);
            compare(part("dock").reveal, 1);
        }
        function test_candy_hover_lifts_only_the_paint_and_respects_reduced_motion() {
            const button = part("pinned-test.app0");
            const icon = part("pinnedImage-test.app0");
            const before = button.mapToItem(root, 0, 0);
            const oldWidth = button.width;
            const oldHeight = button.height;
            mouseMove(button, button.width / 2, button.height / 2);
            tryCompare(button, "hovered", true);
            tryVerify(() => icon.hoverPose.lift > 0 && icon.hoverPose.scale > 1);
            compare(button.mapToItem(root, 0, 0), before);
            compare(button.width, oldWidth);
            compare(button.height, oldHeight);
            compare(scene.launches, 0);
            testTheme.reducedMotion = true;
            tryCompare(icon, "scale", 1);
            compare(icon.hoverPose.lift, 0);
            compare(button.mapToItem(root, 0, 0), before);
            mouseMove(root, root.width / 2, 10);
        }
        function test_launch_outline_uses_request_even_without_motion_anchor() {
            scene.taskMonitor = tasks;
            testTheme.dockAutoHide = false;
            testTheme.reducedMotion = true;
            wait(120);
            const button = part("pinned-test.app1");
            const marker = part("runningIndicator-test.app1");
            mouseClick(button);
            compare(scene.launches, 1);
            compare(button.launchPending, false);
            verify(button.requestPending);
            compare(marker.width, 8);
            tryCompare(marker, "opacity", 1);
            compare(marker.border.width, 1);
            compare(marker.color.a, 0);
            verify(button.Accessible.name.includes("실행 요청 중"));
            scene.cancelLaunchFeedback();
            compare(button.requestPending, false);
            tryCompare(marker, "opacity", 0);
            compare(marker.border.width, 0);
            // A separate case-distinct desktop entry must not borrow this marker.
            verify(scene.trackLaunch("TEST.APP1", "별개의 앱", null));
            compare(button.requestPending, false);
            compare(marker.opacity, 0);
            scene.cancelLaunchFeedback();
        }
        function test_pinned_icon_uses_distinct_press_and_spring_release_curves() {
            testTheme.durationLimit = 1200;
            testTheme.motionDessert = "jelly";
            testTheme.motionOverrides = {curve: "spring", elasticity: 2, damping: 0, dockFactor: 2};
            const icon = part("pinnedImage-test.app0");
            const button = part("pinned-test.app0");
            const motion = part("dockMotion");
            mousePress(button);
            wait(motion.duration("press") + 35);
            fuzzyCompare(icon.pressScale, motion.pressedScale, 0.001, "the press uses its short monotonic curve");
            mouseRelease(button);
            let overshot = false;
            for (let elapsed = 0; elapsed < motion.duration("release") + 80; elapsed += 20) {
                wait(20);
                overshot = overshot || icon.pressScale > 1.001;
            }
            verify(overshot, "the release uses the spring instead of retaining the previous press curve");
            fuzzyCompare(icon.pressScale, 1, 0.001);
            compare(scene.launches, 1);
        }
        function test_reversing_bottom_slide_keeps_the_current_pose() {
            scene.dismissDock();
            wait(120);
            testTheme.durationLimit = 1200;
            testTheme.motionOverrides = {entryStyle: "slide", exitStyle: "sink", dockFactor: 2};
            scene.revealDock(false, true);
            const pose = part("dockMotionTransition");
            wait(45);
            compare(pose.poseX, 0);
            verify(pose.poseY > 0);
            let before = [pose.poseX, pose.poseY, pose.poseScale, pose.fadeAmount];
            scene.dismissDock();
            fuzzyCompare(pose.poseX, before[0], 0.01);
            fuzzyCompare(pose.poseY, before[1], 0.01);
            fuzzyCompare(pose.poseScale, before[2], 0.001);
            fuzzyCompare(pose.fadeAmount, before[3], 0.001);
            wait(45);
            verify(pose.poseY > 0);
            before = [pose.poseX, pose.poseY, pose.poseScale, pose.fadeAmount];
            scene.revealDock(false, true);
            fuzzyCompare(pose.poseX, before[0], 0.01);
            fuzzyCompare(pose.poseY, before[1], 0.01);
            fuzzyCompare(pose.poseScale, before[2], 0.001);
            fuzzyCompare(pose.fadeAmount, before[3], 0.001);
            tryCompare(pose, "running", false);
            compare(pose.poseX, 0);
            compare(pose.poseY, 0);
            compare(pose.poseScale, 1);
            compare(part("dockBody").visible, true);
        }
        // A mouse passing over the bottom of a video or a terminal must not
        // pop the dock up: only resting on the last pixels of the screen does.
        function test_mouse_reveals_only_from_the_bottom_strip_after_resting() {
            scene.dismissDock();
            wait(120);
            const grip = part("edgeArea");
            compare(grip.height, 20, "touch gestures keep only a thin swipe strip");
            const strip = part("edgeHoverStrip");
            verify(strip.height <= 8 && strip.height > 0);
            const above = grip.mapToItem(root, grip.width / 2, Math.max(0, strip.y - 6));
            mouseMove(root, above.x, above.y);
            wait(400);
            compare(scene.dockRequested, false, "hovering above the strip does nothing");
            const edge = strip.mapToItem(root, strip.width / 2, strip.height / 2);
            mouseMove(root, edge.x, edge.y);
            wait(60);
            compare(scene.dockRequested, false, "the dock waits for the pointer to rest");
            tryCompare(scene, "dockRequested", true, 1000);
            compare(scene.dockTouch, false);
        }
        function test_leaving_the_strip_cancels_the_reveal() {
            scene.dismissDock();
            wait(120);
            const strip = part("edgeHoverStrip");
            const edge = strip.mapToItem(root, strip.width / 2, strip.height / 2);
            mouseMove(root, edge.x, edge.y);
            wait(60);
            mouseMove(root, edge.x, edge.y - 30);
            wait(400);
            compare(scene.dockRequested, false);
        }
        function test_fullscreen_waits_longer_before_revealing() {
            compare(part("edgeDwell").interval, 180);
            scene.fullscreenWindow = true;
            compare(part("edgeDwell").interval, 360);
            scene.fullscreenWindow = false;
        }
        function test_menu_pops_up_out_of_its_icon_and_uses_the_app_bar_name() {
            testTheme.durationLimit = 1200;
            const bubble = part("bubble");
            compare(bubble.transformOrigin, Item.Bottom);
            const icon = part("pinned-test.app0");
            mouseClick(icon, icon.width / 2, icon.height / 2, Qt.RightButton);
            tryCompare(bubble, "visible", true);
            tryVerify(() => bubble.pop > 0 && bubble.pop < 1);
            verify(bubble.scale >= 0.9 && bubble.scale < 1.05 && bubble.scale !== 1);
            tryCompare(bubble, "pop", 1, 3000);
            compare(bubble.scale, 1);
            compare(part("dockMenuChoice-1").modelData[0], "pin");
            compare(part("dockMenuChoice-1").modelData[1], "앱 바에서 빼기");
            // Reduced motion shows it at rest.
            part("dock").hideBubble();
            testTheme.reducedMotion = true;
            mouseClick(icon, icon.width / 2, icon.height / 2, Qt.RightButton);
            tryCompare(bubble, "visible", true);
            compare(bubble.pop, 1);
            compare(bubble.scale, 1);
        }
        function test_right_click_opens_the_menu_and_middle_click_starts_a_window() {
            const icon = part("pinned-test.app0");
            mouseClick(icon, icon.width / 2, icon.height / 2, Qt.RightButton);
            const bubble = part("bubble");
            tryCompare(bubble, "visible", true);
            compare(part("dock").bubbleMenu, true);
            compare(scene.launches, 0, "a right click never launches");
            mouseClick(icon, icon.width / 2, icon.height / 2, Qt.MiddleButton);
            compare(scene.launches, 1, "a middle click starts a new window");
            compare(part("dock").bubbleMenu, false);
        }
        function test_secondary_dock_drag_cancels_data() {
            return [{tag: "middle", button: Qt.MiddleButton}, {tag: "right", button: Qt.RightButton}];
        }
        function test_secondary_dock_drag_cancels(data) {
            const pin = part("pinned-test.app0");
            const x = pin.width / 2, y = pin.height / 2;
            mousePress(pin, x, y, data.button);
            mouseMove(pin, -pin.width, y, 20, data.button);
            mouseMove(pin, x, y, 20, data.button);
            mouseRelease(pin, x, y, data.button);
            compare(scene.launches, 0);
            compare(scene.pendingLaunch, null);
            verify(!part("dock").bubbleMenu);
        }
        function test_secondary_dock_press_cannot_start_replacement_entry() {
            const pin = part("pinned-test.app0");
            const pos = pin.mapToItem(root, pin.width / 2, pin.height / 2);
            mousePress(root, pos.x, pos.y, Qt.MiddleButton);
            const entries = scene.pinnedEntries.slice();
            entries[0] = {entry: {id: "test.app0", name: "Replacement"}, pinned: true, running: ""};
            scene.pinnedEntries = entries;
            tryVerify(() => part("pinned-test.app0").row.entry.name === "Replacement");
            mouseRelease(root, pos.x, pos.y, Qt.MiddleButton);
            compare(scene.launches, 0);
            compare(scene.pendingLaunch, null);
        }
        function test_short_touch_on_pin_uses_the_ordinary_route_once() {
            const pin = part("pinned-test.app1");
            const p = pin.mapToItem(root, pin.width / 2, pin.height / 2);
            const tap = touchEvent(root);
            tap.press(0, root, p.x, p.y).commit();
            tap.release(0, root, p.x, p.y).commit();
            compare(scene.launches, 1);
            compare(scene.pendingLaunch.id, "test.app1");
            verify(!part("dock").bubbleMenu);
        }
        function test_status_has_clear_space_and_follows_the_front_app() {
            testTheme.motionEnabled = false;
            scene.taskMonitor = tasks;
            tasks.appCounts = {"test.app0": 1, "test.app1": 2};
            const entries = scene.pinnedEntries.map(row => Object.assign({}, row));
            entries[0].running = "test.app0";
            entries[1].running = "test.app1";
            Artwork.AppIcons.entries = {"test.app0": entries[0].entry, "test.app1": entries[1].entry};
            scene.pinnedEntries = entries;
            const single = part("runningIndicator-test.app0");
            const multiple = part("runningIndicator-test.app1");
            const bead = part("secondWindowDot-test.app1");
            for (const width of [360, 800]) {
                root.width = width;
                scene.activeAppId = "test.app0";
                const icon = part("pinnedImage-test.app0");
                const idle = part("pinnedImage-test.app2");
                compare(icon.y, idle.y);
                verify(icon.y + icon.height + 2 <= single.y);
                compare(single.y + single.height, multiple.y + multiple.height);
                compare(bead.y, multiple.y);
                verify(single.height > multiple.height);
                compare(single.color, testTheme.berry);
                compare(multiple.color, testTheme.secondary);
                compare(bead.color, multiple.color);
                scene.activeAppId = "test.app1";
                verify(multiple.height > single.height);
                compare(multiple.color, testTheme.berry);
                compare(bead.color, multiple.color);
                compare(bead.height, multiple.height);
                compare(single.color, testTheme.secondary);
            }
        }
        function test_hidden_dock_settles_window_changes_without_a_replay() {
            testTheme.durationLimit = 700;
            scene.taskMonitor = tasks;
            const entries = scene.pinnedEntries.map(row => Object.assign({}, row));
            entries[1].running = "test.app1";
            scene.pinnedEntries = entries;
            const marker = part("runningIndicator-test.app1");
            const bead = part("secondWindowDot-test.app1");
            tryVerify(() => marker.width > 4 && marker.width < 14);
            scene.dismissDock();
            compare(marker.width, 14);
            compare(marker.opacity, 1);
            tasks.appCounts = {"test.app1": 2};
            compare(marker.width, 6);
            compare(bead.opacity, 1);
            testTheme.reducedMotion = true;
            entries[1].running = "";
            scene.pinnedEntries = entries.slice();
            compare(bead.opacity, 0);
            compare(marker.opacity, 0);
            scene.revealDock(false, true);
            compare(marker.opacity, 0);
        }
        function test_window_bead_split_is_centered_and_can_reverse() {
            testTheme.durationLimit = 700;
            testTheme.dockAutoHide = false;
            scene.taskMonitor = tasks;
            tasks.appCounts = {"test.app1": 1};
            const entries = scene.pinnedEntries.map(row => Object.assign({}, row));
            entries[1].running = "test.app1";
            scene.pinnedEntries = entries;
            const marker = part("runningIndicator-test.app1");
            const bead = part("secondWindowDot-test.app1");
            const button = part("pinned-test.app1");
            const hitWidth = button.width;
            tryCompare(marker, "width", 14, 2000);
            compare(marker.splitProgress, 0);
            compare(bead.opacity, 0);
            tasks.appCounts = {"test.app1": 2};
            tryVerify(() => marker.splitProgress > 0 && marker.splitProgress < 1, 2000);
            const p = marker.splitPose.progress;
            fuzzyCompare(bead.x - (marker.x + marker.width), 4 * p, 0.01);
            fuzzyCompare(marker.x + bead.x + bead.width, marker.parent.width, 0.01);
            compare(button.width, hitWidth);
            tasks.appCounts = {"test.app1": 1};
            fuzzyCompare(marker.splitProgress, p, 0.02);
            tryCompare(marker, "splitProgress", 0, 2000);
            compare(bead.opacity, 0);
            tasks.appCounts = {"test.app1": 2};
            tryVerify(() => marker.splitProgress > 0 && marker.splitProgress < 1, 2000);
            testTheme.reducedMotion = true;
            compare(marker.splitProgress, 1);
            compare(marker.width, 6);
            compare(bead.width, 6);
            fuzzyCompare(bead.x - (marker.x + marker.width), 4, 0.01);
            compare(scene.launches, 0);
        }
        function test_several_windows_show_two_dots_and_can_be_closed() {
            scene.taskMonitor = tasks;
            tasks.appCounts = {"test.app1": 3, "test.app2": 1};
            const entries = scene.pinnedEntries.map(row => Object.assign({}, row));
            entries[1].running = "test.app1";
            entries[2].running = "test.app2";
            scene.pinnedEntries = entries;
            tryCompare(part("secondWindowDot-test.app1"), "opacity", 1);
            compare(part("runningIndicator-test.app1").width, 6);
            compare(part("secondWindowDot-test.app2").opacity, 0, "one window keeps one bar");
            tryCompare(part("runningIndicator-test.app2"), "width", 14);
            compare(part("secondWindowDot-test.app0").opacity, 0);
            // A tap on a running app goes to the task model with this output's bounds.
            scene.revealDock(false, true);
            wait(120);
            mouseClick(part("pinned-test.app1"));
            compare(JSON.stringify(tasks.activated), JSON.stringify(["test.app1"]));
            compare(tasks.lastRect.width, root.width);
            compare(scene.launches, 0);
            // The menu of a running app closes its windows.
            scene.revealDock(false, true);
            wait(120);
            part("pinned-test.app1").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Menu);
            tryCompare(part("bubble"), "visible", true);
            const close = part("dockMenuChoice-1");
            compare(close.modelData[0], "close");
            compare(close.modelData[1], "창 닫기");
            verify(close.height >= 48);
            close.clicked();
            compare(JSON.stringify(tasks.closed), JSON.stringify(["test.app1"]));
            // An app without a window offers no close.
            scene.revealDock(false, true);
            wait(120);
            part("pinned-test.app0").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Menu);
            tryCompare(part("bubble"), "visible", true);
            compare(part("dockMenuChoice-1").modelData[0], "pin");
            scene.taskMonitor = null;
        }
        function test_front_app_and_attention_are_marked() {
            scene.taskMonitor = tasks;
            tasks.appCounts = {"test.app1": 1, "test.app2": 1, "App3-Window": 2};
            const entries = scene.pinnedEntries.map(row => Object.assign({}, row));
            entries[1].running = "test.app1";
            entries[2].running = "test.app2";
            entries[3].running = "App3-Window";
            // Resolve indicators through the same catalogue objects as the dock rows.
            Artwork.AppIcons.entries = {
                "test.app1": entries[1].entry,
                "test.app2": entries[2].entry,
                "test.app3": null, // Ambiguous folded desktop ID.
                "app3-window": entries[3].entry
            };
            scene.pinnedEntries = entries;
            const front = part("pinned-test.app1");
            const other = part("pinned-test.app2");
            compare(front.frontApp, false, "no app is in front yet");
            scene.activeAppId = "test.app1";
            compare(front.frontApp, true);
            compare(other.frontApp, false);
            compare(part("pinned-test.app0").frontApp, false, "an app without a window is never in front");
            tryCompare(part("runningIndicator-test.app1"), "width", 22);
            tryCompare(part("runningIndicator-test.app2"), "width", 14);
            verify(front.Accessible.name.indexOf("사용 중") >= 0, front.Accessible.name);
            verify(other.Accessible.name.indexOf("사용 중") < 0, other.Accessible.name);
            // Several windows keep two beads; the foreground stretches the first one.
            const multi = part("pinned-test.app3");
            scene.activeAppId = "TEST.APP3";
            tasks.attentionIds = ["TEST.APP3"];
            compare(multi.frontApp, false);
            compare(multi.wantsAttention, false);
            scene.activeAppId = "App3-Window";
            compare(multi.frontApp, true);
            compare(front.frontApp, false);
            const multiMarker = part("runningIndicator-test.app3");
            const multiDot = part("secondWindowDot-test.app3");
            tryCompare(multiMarker, "width", 16);
            tryCompare(multiDot, "opacity", 1);
            fuzzyCompare(multiDot.x - (multiMarker.x + multiMarker.width), 4, 0.01);
            fuzzyCompare(multiMarker.x + multiDot.x + multiDot.width, multiMarker.parent.width, 0.01);
            tryCompare(part("runningIndicator-test.app1"), "width", 14);
            // A window asking for attention marks its icon, unless it is already in front.
            compare(part("attentionDot-test.app2").visible, false);
            tasks.attentionIds = ["TEST.APP2", "APP3-WINDOW"];
            compare(other.wantsAttention, true);
            compare(part("pinned-test.app3").wantsAttention, false, "the app in front already has the user's eyes");
            tryCompare(part("attentionDot-test.app2"), "visible", true);
            compare(part("attentionDot-test.app3").visible, false);
            verify(other.Accessible.name.indexOf("확인 필요") >= 0, other.Accessible.name);
            // A hidden app bar still says so on its edge grip.
            const pill = part("dockEdgePill");
            scene.dismissDock();
            tryCompare(pill, "visible", true);
            compare(pill.attention, true);
            compare(Qt.colorEqual(pill.color, testTheme.berry), true);
            tasks.attentionIds = [];
            compare(pill.attention, false);
            compare(Qt.colorEqual(pill.color, testTheme.secondary), true);
            compare(other.wantsAttention, false);
            scene.taskMonitor = null;
        }
        function test_new_dock_icon_entry_keeps_existing_buttons_and_fixed_hit_slots() {
            testTheme.durationLimit = 1200;
            const original = part("pinned-test.app0");
            const width = original.width;
            scene.pinnedEntries = scene.pinnedEntries.slice(0, 2);
            scene.pinnedEntries = scene.pinnedEntries.concat([
                {entry: {id: "test.extra", name: "추가 앱"}, pinned: false, running: "test.extra"}
            ]);
            const added = part("pinned-test.extra");
            const pose = part("dockIconEntry-test.extra");
            tryVerify(() => pose.running);
            compare(part("pinned-test.app0"), original);
            compare(added.width, width);
            verify(added.height >= 48);
            compare(added.scale, 1, "the button hit slot does not scale");
            testTheme.reducedMotion = true;
            tryCompare(pose, "running", false);
            compare(added.contentItem.scale, 1);
            compare(added.contentItem.opacity, 1);
            scene.pinnedEntries = scene.pinnedEntries.filter(row => row.entry.id !== "test.extra");
            tryVerify(() => findChild(scene, "pinned-test.extra") === null);
            compare(part("pinned-test.app0"), original);
        }
        function test_window_card_entry_reuses_survivors_and_retires_stale_cards() {
            testTheme.durationLimit = 1200;
            scene.taskMonitor = tasks;
            tasks.appCounts = {"test.app1": 2};
            const entries = scene.pinnedEntries.map(row => Object.assign({}, row));
            entries[1].running = "test.app1";
            scene.pinnedEntries = entries;
            tasks.cards = [{key: "101", title: "첫 창", minimized: false},
                           {key: "102", title: "둘째 창", minimized: false}];
            ++tasks.windowRevision;
            const icon = part("pinned-test.app1");
            mouseClick(icon, icon.width / 2, icon.height / 2, Qt.RightButton);
            const first = part("dockWindowCard-101");
            tryCompare(first, "entering", false, 3000);
            tasks.cards = [{key: "101", title: "새 제목", minimized: false},
                           {key: "103", title: "새 창", minimized: false}];
            ++tasks.windowRevision;
            compare(part("dockWindowCard-101"), first);
            verify(!first.entering);
            const next = part("dockWindowCard-103");
            tryVerify(() => next.entering);
            compare(next.scale, 1, "window action slots do not scale with entry");
            verify(part("dockWindowClose-103").height >= 48);
            tryVerify(() => findChild(scene, "dockWindowCard-102") === null);
            testTheme.reducedMotion = true;
            tryCompare(next, "entering", false);
            compare(part("dockWindowHeader-103").scale, 1);
            part("dock").hideBubble();
            tryVerify(() => findChild(scene, "dockWindowCard-103") === null);
            compare(tasks.cardActions.length, 0);
        }
        function test_window_cards_use_individual_keys_and_handle_stale_windows() {
            scene.taskMonitor = tasks;
            tasks.appCounts = {"test.app1": 2};
            const entries = scene.pinnedEntries.map(row => Object.assign({}, row));
            entries[1].running = "test.app1";
            scene.pinnedEntries = entries;
            tasks.cards = [{key: "101", title: "첫 창", minimized: false},
                           {key: "102", title: "둘째 창", minimized: true}];
            ++tasks.windowRevision;
            const icon = part("pinned-test.app1");
            mouseClick(icon, icon.width / 2, icon.height / 2, Qt.RightButton);
            tryCompare(part("dockWindowCards"), "visible", true);
            part("dockWindowClose-102").clicked();
            compare(JSON.stringify(tasks.cardActions), JSON.stringify([{id: "test.app1", key: "102", close: true}]));
            const survivingButton = part("dockWindowOpen-101");
            tasks.cards = [{key: "101", title: "변경한 제목", minimized: false}];
            ++tasks.windowRevision;
            tryVerify(() => part("dock").previewRows.length === 1);
            compare(part("dockWindowOpen-101"), survivingButton, "a surviving card must preserve its delegate");
            tryCompare(survivingButton, "label", "변경한 제목 열기");
            part("dock").windowAction("102", true);
            compare(tasks.cardActions.length, 1, "a stale card must not act on another window");
            part("dockWindowOpen-101").clicked();
            compare(tasks.cardActions.length, 2);
            compare(tasks.cardActions[1].key, "101");
            compare(tasks.cardActions[1].close, false);
        }
        function test_first_launch_anchor_waits_for_exact_task_and_cancels() {
            scene.taskMonitor=tasks;
            testTheme.dockAutoHide=false;
            testTheme.motionOverrides={dockWindowAnchor:"on"};
            wait(120);
            const source=part("pinned-test.app1");
            mouseClick(source);
            compare(scene.launches,1);
            compare(tasks.anchorCalls.length,0);
            verify(source.launchPending);
            tasks.appCounts={"unrelated.app":1};
            compare(tasks.anchorCalls.length,0);
            verify(source.launchPending);
            tasks.appCounts={"unrelated.app":1,"test.app1":1};
            compare(tasks.anchorCalls.length,1);
            compare(tasks.anchorCalls[0].id,"test.app1");
            compare(source.launchPending,false);
            tasks.appCounts={"test.app1":2};
            compare(tasks.anchorCalls.length,1);
            const second=part("pinned-test.app0");
            mouseClick(second);
            verify(second.launchPending);
            testTheme.reducedMotion=true;
            compare(second.launchPending,false);
            tasks.appCounts={"test.app0":1,"test.app1":2};
            compare(tasks.anchorCalls.length,1);
            testTheme.reducedMotion=false;
            const expiry=part("dockLaunchAnchorExpiry");
            expiry.interval=50;
            const third=part("pinned-test.app2");
            mouseClick(third);
            verify(third.launchPending);
            tryCompare(third,"launchPending",false,1000);
            tasks.appCounts={"test.app0":1,"test.app1":2,"test.app2":1};
            compare(tasks.anchorCalls.length,1);
            testTheme.dockAutoHide=true;
            scene.revealDock(false,true);
            wait(120);
            mouseClick(part("pinned-test.app2"));
            compare(scene.pendingLaunchAnchor,null,"hidden dock must not publish late geometry");
        }
        function test_native_window_anchor_precedes_activation_and_preserves_defaults() {
            scene.taskMonitor=tasks;
            tasks.appCounts={"test.app1":1};
            const entries=scene.pinnedEntries.map(row=>Object.assign({},row));
            entries[1].running="test.app1";
            scene.pinnedEntries=entries;
            wait(30);
            mouseClick(part("pinned-test.app1"));
            compare(tasks.anchorCalls.length,0);
            compare(tasks.actionOrder,["activate"]);
            scene.revealDock(false,true);
            wait(120);
            testTheme.motionOverrides={dockWindowAnchor:"on"};
            mouseClick(part("pinned-test.app1"));
            compare(tasks.actionOrder,["activate","anchor","activate"]);
            compare(tasks.anchorCalls.length,1);
            verify(tasks.anchorCalls[0].visible && tasks.anchorCalls[0].width>=48);
            compare(tasks.anchorCalls[0].rect.width,root.width);
            compare(tasks.anchorCalls[0].id,"test.app1");
            compare(scene.launches,0);
            scene.revealDock(false,true);
            wait(120);
            testTheme.reducedMotion=true;
            mouseClick(part("pinned-test.app1"));
            compare(tasks.anchorCalls.length,1);
            compare(tasks.activated.length,3);
        }
        function test_toggles_open_and_close_with_their_origin() {
            compare(scene.togglePage("apps"), true);
            compare(scene.page, "apps");
            compare(scene.togglePage("apps"), true);
            compare(scene.page, "");
            scene.togglePage("windows", "lead");
            compare(scene.sheetOrigin, "lead");
            scene.togglePage("controls");
            compare(scene.page, "controls");
            compare(scene.sheetOrigin, "", "a sheet from anywhere else is not placed by the chip");
            scene.page = "";
            scene.dismissDock();
            scene.toggleDock();
            tryCompare(scene, "dockRequested", true);
            scene.toggleDock();
            compare(scene.dockRequested, false);
        }
        // C8: windows opening or closing must not rebuild the dock icons.
        function test_window_changes_keep_icons_and_the_open_menu() {
            const second = part("pinned-test.app1");
            const third = part("pinned-test.app2");
            second.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Menu);
            const bubble = part("bubble");
            tryCompare(bubble, "visible", true);
            wait(100);
            const x = bubble.x;
            const entries = scene.pinnedEntries.map(row => Object.assign({}, row));
            entries[1].running = "test.app1";
            entries.splice(9, 1);
            scene.pinnedEntries = entries;
            wait(20);
            compare(part("pinned-test.app1"), second, "the icon with the menu is the same delegate");
            compare(part("pinned-test.app2"), third, "its neighbours too");
            compare(findChild(scene, "pinned-test.app9"), null, "a closed app's icon leaves");
            compare(bubble.visible, true, "the menu stays open");
            compare(bubble.x, x, "and stays above its icon");
            compare(second.row.running, "test.app1", "the running state updates in place");
            const renamed = scene.pinnedEntries.slice();
            renamed[2] = {entry: {id: "test.app2", name: "새 이름"}, pinned: true, running: ""};
            scene.pinnedEntries = renamed;
            compare(part("pinned-test.app2"), third);
            compare(third.row.entry.name, "새 이름", "a replaced entry is read again");
        }
        // C24: a busy sheet (두 창 나란히) refuses every open and close, and a
        // refused open leaves no calendar or search text for a later one.
        function test_busy_sheet_refuses_ipc_open_and_close_without_leftovers() {
            scene.page = "windows";
            scene.pageContent.item = {operationBusy: true};
            compare(scene.closeSheet(), false);
            compare(scene.page, "windows", "closePage waits for the operation");
            scene.openCalendar();
            compare(scene.calendarOpen, false);
            scene.openAppSearch("메모");
            compare(scene.initialQuery, "");
            compare(scene.page, "windows");
            scene.pageContent.item = null;
            scene.openAppSearch("메모");
            compare(scene.page, "apps");
            compare(scene.initialQuery, "메모");
            scene.openCalendar();
            compare(scene.page, "controls");
            compare(scene.calendarOpen, true);
            compare(scene.closeSheet(), true);
            compare(scene.page, "");
            scene.initialQuery = "";
            scene.calendarOpen = false;
        }
        // C21: a sheet opened on one output closes the other output's sheet,
        // so only one asks for exclusive keyboard focus.
        function test_one_sheet_across_outputs() {
            const other = createTemporaryObject(dockComponent, root);
            const owner = createTemporaryObject(sheetOwnerComponent, root);
            scene.sheetOwner = owner;
            other.sheetOwner = owner;
            scene.openPage("controls");
            compare(owner.owner, scene);
            other.openPage("apps");
            compare(other.page, "apps");
            compare(scene.page, "", "the first output's sheet closed");
            compare(owner.owner, other);
            // A busy operation keeps its sheet.
            other.pageContent.item = {operationBusy: true};
            scene.openPage("controls");
            compare(other.page, "apps");
            other.pageContent.item = null;
            scene.page = "";
            other.page = "";
            compare(owner.owner, null);
            scene.sheetOwner = null;
        }
        function menuKinds() {
            const kinds = [];
            for (let i = 0; ; ++i) {
                const choice = findChild(scene, "dockMenuChoice-" + i);
                if (!choice) return kinds;
                kinds.push(choice.modelData[0]);
            }
        }
        function focusedChoice() {
            for (let i = 0; ; ++i) {
                const choice = findChild(scene, "dockMenuChoice-" + i);
                if (!choice) return "";
                if (choice.activeFocus) return choice.modelData[0];
            }
        }
        function test_keyboard_on_app_keeps_auto_hide_protection_until_escape() {
            scene.revealDock(true, true);
            tryCompare(scene, "dockKeyboardGrant", false);
            tryCompare(part("dockApps"), "visualFocus", true);
            keyClick(Qt.Key_Right);
            compare(part("pinned-test.app0").visualFocus, true);
            compare(scene.dockProtected, true);
            keyClick(Qt.Key_Escape);
            compare(scene.dockRequested, false);
            compare(scene.dockProtected, false);
        }
        function test_app_focus_ring_stays_inside_scroller_after_resize() {
            testTheme.highContrast = true;
            testTheme.reducedMotion = true;
            const scroll = part("pinnedScroll");
            const button = part("pinned-test.app9");
            button.forceActiveFocus(Qt.TabFocusReason);
            const ring = findChild(button.background, "pressFocusRing");
            verify(!!ring, "Object exists");
            tryCompare(ring, "visible", true);
            for (const width of [800, 360]) {
                root.width = width;
                tryVerify(() => scroll.width <= root.width && button.width === (width < 600 ? 48 : 56));
                tryVerify(() => {
                    const p = ring.mapToItem(scroll, 0, 0);
                    return p.x >= 0 && p.y >= 0 && p.x + ring.width <= scroll.width
                        && p.y + ring.height <= scroll.height;
                }, 500);
                verify(button.width >= 48 && button.height >= 48);
            }
            compare(button.visualFocus, true);
        }
        function test_app_menu_honours_large_type_on_compact_output() {
            root.width = 360;
            const original = testTheme.typeScale;
            try {
                testTheme.typeScale = {caption: 18, control: 21, body: 22};
                part("pinned-test.app1").forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Menu);
                const action = part("dockMenuChoice-1");
                const bubble = part("bubble");
                compare(action.contentItem.font.pixelSize, 21);
                verify(action.contentItem.implicitWidth <= action.contentItem.width);
                verify(action.height >= 48 && action.width >= 48);
                verify(bubble.x >= 0 && bubble.x + bubble.width <= root.width);
                compare(action.Accessible.name, "앱 바에서 빼기");
            } finally {
                testTheme.typeScale = original;
            }
        }
        function test_return_and_arrows_drive_the_dock_from_the_keyboard() {
            const apps = part("dockApps");
            apps.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            verify(part("pinned-test.app0").activeFocus, "Right moves to the first app");
            keyClick(Qt.Key_Right);
            verify(part("pinned-test.app1").activeFocus);
            keyClick(Qt.Key_Left);
            keyClick(Qt.Key_Left);
            verify(apps.activeFocus);
            keyClick(Qt.Key_Left);
            verify(part("dockWindows").activeFocus, "Left wraps to the last button");
            keyClick(Qt.Key_Left);
            verify(part("dockHome").activeFocus);
            const icon = part("pinned-test.app2");
            verify(icon.activateFromKey({key: Qt.Key_Return, modifiers: Qt.NoModifier, isAutoRepeat: true, accepted: false}));
            compare(scene.launches, 0, "a held Return does not launch again");
            icon.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(scene.launches, 1);
            scene.revealDock(false, true);
            wait(120);
            part("dockWindows").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Enter, Qt.KeypadModifier);
            compare(scene.page, "windows", "TouchButton handles Enter for the dock buttons");
        }
        function test_modified_key_does_not_launch_pin_data() {
            return [
                {tag: "ctrl-return", key: Qt.Key_Return, modifiers: Qt.ControlModifier, plain: Qt.Key_Return},
                {tag: "shift-keypad-enter", key: Qt.Key_Enter, modifiers: Qt.ShiftModifier | Qt.KeypadModifier, plain: Qt.Key_Enter},
                {tag: "alt-select", key: Qt.Key_Select, modifiers: Qt.AltModifier, plain: Qt.Key_Select},
                {tag: "meta-return", key: Qt.Key_Return, modifiers: Qt.MetaModifier, plain: Qt.Key_Space}
            ];
        }
        function test_modified_key_does_not_launch_pin(data) {
            const icon = part("pinned-test.app1");
            icon.forceActiveFocus(Qt.TabFocusReason);
            keyClick(data.key, data.modifiers);
            compare(scene.launches, 0);
            compare(scene.pendingLaunch, null);
            verify(icon.activeFocus);
            keyClick(data.plain);
            compare(scene.launches, 1);
        }
        function test_modified_key_does_not_close_window_from_dock_menu() {
            scene.taskMonitor = tasks;
            tasks.standalone = true;
            const entries = scene.pinnedEntries.slice();
            entries[1] = Object.assign({}, entries[1], {running: "test.app1"});
            scene.pinnedEntries = entries;
            const icon = part("pinned-test.app1");
            icon.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Menu);
            tryVerify(() => focusedChoice() === "new");
            const close = part("dockMenuChoice-1");
            compare(close.modelData[0], "close");
            close.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return, Qt.ControlModifier);
            compare(tasks.closed, []);
            verify(close.activeFocus);
            keyClick(Qt.Key_Enter, Qt.KeypadModifier);
            compare(tasks.closed, ["test.app1"]);
        }
        function test_keyboard_menu_stays_until_esc_or_focus_leaves() {
            const icon = part("pinned-test.app1");
            const dock = part("dock");
            // A long press (here a right click) keeps its menu much longer than a label.
            mouseClick(icon, icon.width / 2, icon.height / 2, Qt.RightButton);
            tryCompare(dock, "bubbleMenu", true);
            compare(dock.bubbleHeld, true);
            verify(part("dockBubbleRest").interval >= 30000);
            dock.hideBubble();
            compare(part("dockBubbleRest").interval, 5000);
            icon.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_F10, Qt.ShiftModifier);
            tryCompare(dock, "bubbleMenu", true);
            tryCompare(dock, "bubbleByKey", true);
            tryVerify(() => focusedChoice() === "new", 1000, "Shift+F10 opens the menu on its first choice");
            const rest = part("dockBubbleRest");
            rest.interval = 30;
            rest.restart();
            wait(150);
            compare(dock.bubbleMenu, true, "a keyboard menu does not time out");
            keyClick(Qt.Key_Escape);
            compare(dock.bubbleMenu, false, "Esc closes the menu");
            verify(icon.activeFocus, "and returns to its icon");
            compare(scene.dockRequested, true, "without hiding the dock");
            keyClick(Qt.Key_Menu);
            tryCompare(dock, "bubbleMenu", true);
            tryVerify(() => focusedChoice() === "new");
            part("dockApps").forceActiveFocus(Qt.TabFocusReason);
            tryCompare(dock, "bubbleMenu", false, 1000, "the menu closes when the keyboard leaves it");
        }
        function test_keyed_icon_reorder_retargets_and_keeps_button_identity() {
            testTheme.durationLimit = 1200;
            const icon = part("pinned-test.app1");
            const original = scene.pinnedEntries.slice();
            const oldX = icon.x;
            const swapped = original.slice();
            swapped[0] = original[1];
            swapped[1] = original[0];
            scene.pinnedEntries = swapped;
            tryCompare(icon, "x", 0);
            compare(part("pinned-test.app1"), icon);
            verify(icon.reordering);
            verify(icon.orderOffset > 0 && icon.orderOffset <= oldX + 0.01);
            const paintedX = icon.x + icon.orderOffset;
            scene.pinnedEntries = original;
            compare(part("pinned-test.app1"), icon);
            fuzzyCompare(icon.x + icon.orderOffset, paintedX, 0.01);
            testTheme.reducedMotion = true;
            compare(icon.reordering, false);
            compare(icon.orderOffset, 0);
            compare(icon.x, oldX);
            verify(icon.width >= 48 && icon.height >= 48);
        }
        function test_pinned_apps_move_forward_and_back_from_their_menu() {
            testTheme.pinnedApps = ["test.app0", "test.app1", "test.app2"];
            const dock = part("dock");
            const icon = part("pinned-test.app1");
            icon.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Menu);
            tryCompare(dock, "bubbleMenu", true);
            compare(menuKinds(), ["new", "pin", "forward", "backward"]);
            const forward = part("dockMenuChoice-2");
            compare(forward.modelData[1], "앞으로 옮기기");
            compare(part("dockMenuChoice-3").modelData[1], "뒤로 옮기기");
            const bubble = part("bubble");
            verify(bubble.x >= 0 && bubble.x + bubble.width <= dock.width, "four choices fit");
            for (let i = 0; i < 4; ++i) {
                const choice = part("dockMenuChoice-" + i);
                verify(choice.height >= 48);
                const p = choice.mapToItem(bubble, 0, 0);
                verify(p.x >= 0 && p.x + choice.width <= bubble.width, "choice " + i + " stays inside the menu");
            }
            forward.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(testTheme.pinnedApps, ["test.app1", "test.app0", "test.app2"]);
            tryCompare(dock, "bubbleMenu", true, 1000, "the menu comes back for another step");
            tryVerify(() => menuKinds().indexOf("forward") < 0, 1000, "the first app cannot move further forward");
            tryVerify(() => focusedChoice() === "backward", 1000, "the keyboard stays on moving");
            keyClick(Qt.Key_Return);
            compare(testTheme.pinnedApps, ["test.app0", "test.app1", "test.app2"]);
            tryVerify(() => focusedChoice() === "backward");
            keyClick(Qt.Key_Escape);
            compare(dock.bubbleMenu, false);
            // An app that is not saved as a pin offers no move.
            testTheme.pinnedApps = [];
            keyClick(Qt.Key_Menu);
            tryCompare(dock, "bubbleMenu", true);
            compare(menuKinds(), ["new", "pin"]);
            keyClick(Qt.Key_Escape);
        }
        function test_running_apps_past_ten_icons_gather_on_overflow() {
            compare(part("dockOverflow").visible, false, "ten icons fit without it");
            const entries = scene.pinnedEntries.map(row => Object.assign({}, row));
            for (let i = 10; i < 13; ++i)
                entries.push({entry: {id: "test.app" + i, name: "테스트 앱 " + i}, pinned: false, running: "test.app" + i});
            scene.pinnedEntries = entries;
            const more = part("dockOverflow");
            tryCompare(more, "visible", true);
            compare(more.text, "+3");
            compare(more.label, "열린 앱 3개 더 보기");
            compare(findChild(scene, "pinned-test.app10"), null, "the eleventh app is not squeezed in");
            verify(more.width >= 48 && more.height >= 48);
            const p = more.mapToItem(part("dockBody"), 0, 0);
            verify(p.x >= 0 && p.x + more.width <= part("dockBody").width + 1, "it stays inside the dock");
            part("dockWindows").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Left);
            keyClick(Qt.Key_Left);
            verify(more.activeFocus, "the arrows reach it");
            mouseClick(more);
            compare(scene.page, "windows");
        }
        function test_standalone_click_activates_on_own_output() {
            tasks.standalone = true;
            scene.taskMonitor = tasks;
            scene.pinnedEntries = [{entry: {id: "Editor", name: "Editor"}, pinned: true, running: "Editor"}];
            mouseClick(part("pinned-Editor"));
            tryCompare(tasks, "activated", ["Editor"]);
            compare(tasks.activationOwner, scene);
            compare(tasks.activationOutput, output.name);
            compare(tasks.lastRect, Qt.rect(0, 0, root.width, root.height));
        }
        function test_recent_dispatch_preserves_the_first_cold_request_and_deliberate_actions() {
            const a = scene.pinnedEntries[0], b = scene.pinnedEntries[1];
            scene.launchPinned(a, null);
            const first = scene.pendingLaunch;
            scene.appLauncher.dispatchedIds = [a.entry.id];
            scene.launchPinned(a, null);
            compare(scene.launches, 1);
            verify(scene.pendingLaunch === first, "a repeat must not replace the original feedback");
            scene.launchNewWindow(a.entry);
            compare(scene.launches, 2);
            scene.retryLaunch(first);
            compare(scene.launches, 3, "an explicit retry bypasses the ordinary click guard");
            scene.launchPinned(Object.assign({}, a, {menuRetry: true}), null);
            compare(scene.launches, 4, "a retry from a closed drawer is deliberate too");
            scene.launchPinned(b, null);
            compare(scene.launches, 5);
            scene.launchPinned(a, null);
            compare(scene.launches, 5);
            compare(scene.pendingLaunch.id, b.entry.id, "a stale duplicate must not replace another app's feedback");
            tasks.standalone = true;
            scene.taskMonitor = tasks;
            scene.launchPinned(Object.assign({}, a, {running: a.entry.id}), null);
            compare(tasks.activated, [a.entry.id]);
            compare(scene.launches, 5);
            scene.appLauncher.dispatchedIds = [];
            scene.launchPinned(a, null);
            compare(scene.launches, 6);
        }
        function test_launch_feedback_settles_when_window_model_reports_app_without_count() {
            scene.taskMonitor = tasks;
            tasks.standalone = true;
            verify(scene.trackLaunch("test.app3", "테스트 앱 3"));
            tasks.appIds = ["test.app3"];
            tryCompare(scene, "pendingLaunch", null);
        }
        function test_launch_feedback_follows_the_app_even_with_auto_hide() {
            compare(testTheme.dockAutoHide, true);
            scene.taskMonitor = tasks;
            const feedback = part("dockLaunchFeedback");
            mouseClick(part("pinned-test.app3"));
            compare(scene.launches, 1);
            compare(scene.islandNotice, "‘테스트 앱 3’ 여는 중…");
            verify(feedback.running);
            compare(feedback.interval, 10000, "ten seconds by default");
            tasks.appCounts = {"test.app3": 1};
            compare(scene.islandNotice, "", "the notice leaves once the app is running");
            compare(feedback.running, false);
            // A background app can start successfully without opening a window.
            tasks.standalone = true;
            scene.launchFeedbackTimeout = 1000;
            scene.revealDock(false, true);
            wait(120);
            mouseClick(part("pinned-test.app4"));
            compare(scene.islandNotice, "‘테스트 앱 4’ 여는 중…");
            verify(typeof scene.pendingLaunch.retry === "function");
            tryCompare(scene, "islandNotice", "‘테스트 앱 4’ 창을 확인하지 못했습니다. 열린 창을 확인해 주세요.", 3000);
            compare(scene.pendingLaunch, null);
            compare(feedback.running, false);
            compare(scene.launches, 2, "a missing window must never retrigger a launch");
            compare(scene.islandNoticeAction.label, "다시 시도");
            compare(scene.islandNoticeAction.name, "‘테스트 앱 4’ 실행 다시 시도");
            scene.islandNoticeAction.run();
            compare(scene.launches, 3, "다시 시도 launches it again");
            compare(scene.islandNotice, "‘테스트 앱 4’ 여는 중…");
            scene.cancelLaunchFeedback();
            compare(scene.islandNotice, "");
            // An app that is already running needs no feedback.
            compare(scene.trackLaunch("test.app3", "테스트 앱 3"), false);
            scene.taskMonitor = null;
        }
        function test_launch_feedback_does_not_accept_case_collisions_or_wrong_retry() {
            scene.taskMonitor = tasks;
            const upper = {id:"Editor", name:"대문자 앱"}, lower = {id:"editor", name:"소문자 앱"};
            Artwork.AppIcons.entries = {editor:null, upper:upper, lower:lower};
            Artwork.AppIcons.exactEntries = {Editor:upper, editor:lower};
            tasks.appCounts = {editor:1};
            verify(scene.trackLaunch("Editor",upper.name));
            compare(scene.pendingLaunch.id,"Editor");
            for (const id of ["EDITOR", "editor"]) {
                const counts = {};
                counts[id] = 1;
                tasks.appCounts = counts;
                verify(scene.pendingLaunch !== null);
            }
            tasks.appCounts = {LOWER:1};
            verify(scene.pendingLaunch !== null);
            tasks.appCounts = {UPPER:1};
            compare(scene.pendingLaunch,null);
            tasks.appCounts = {};
            // A retry must use the exact installed entry, not a folded alias.
            scene.retryLaunch({id:"Editor",desktopId:"Editor",name:upper.name});
            compare(scene.pendingLaunch.desktopId,"Editor");
            compare(scene.launches,1);
            scene.cancelLaunchFeedback();
            Artwork.AppIcons.exactEntries = {};
            Artwork.AppIcons.entries = {editor:lower};
            scene.retryLaunch({id:"Editor",desktopId:"Editor",name:upper.name});
            compare(scene.launches,1);
            scene.retryLaunch({id:"Editor",desktopId:"Editor",name:upper.name,retry:lower});
            compare(scene.launches,1);
        }
        function test_dock_matches_app_identity_using_provider_capability() {
            const upper = {id: "Editor"}, lower = {id: "editor"};
            Artwork.AppIcons.entries = {editor: null, upper: upper, lower: lower};
            Artwork.AppIcons.exactEntries = {Editor: upper, editor: lower};
            tasks.standalone = true;
            scene.taskMonitor = tasks;
            tasks.appIds = ["editor"];
            verify(!scene.rowIsApp({entry: lower}, "editor"));
            verify(!scene.rowIsApp({entry: upper}, "EDITOR"));
            verify(scene.rowIsApp({entry: upper}, "UPPER"));
            verify(!scene.appIsRunning("editor"));
            tasks.exactAppIds = true;
            verify(scene.rowIsApp({entry: lower}, "editor"));
            verify(scene.rowIsApp({entry: upper}, "Editor"));
            verify(!scene.rowIsApp({entry: upper}, "editor"));
            verify(!scene.rowIsApp({entry: lower}, "Editor"));
            verify(scene.appIsRunning("editor"));
            verify(!scene.appIsRunning("Editor"));
            tasks.appIds = ["EDITOR"];
            verify(!scene.appIsRunning("Editor"));
            verify(!scene.appIsRunning("editor"));
            tasks.exactAppIds = false;
            tasks.appIds = ["LOWER"];
            verify(scene.appIsRunning("editor"));
            verify(!scene.appIsRunning("Editor"));
            tasks.appIds = ["UPPER"];
            verify(scene.appIsRunning("Editor"));
            tasks.appCounts = {Unknown: 1};
            verify(scene.appIsRunning("Unknown"));
            verify(!scene.appIsRunning("unknown"));
        }
        function test_profile_preparation_defers_retry_until_handoff() {
            scene.taskMonitor = tasks;
            scene.launchFeedbackTimeout = 1000;
            const id = "test.app3";
            const feedback = part("dockLaunchFeedback");
            let retries = 0;
            scene.trackLaunch(id, "테스트 앱 3", () => { ++retries; });
            scene.appLauncher.pendingProfiles = [id];
            const request = scene.pendingLaunch;
            // Deliver the timer directly to avoid depending on host scheduling.
            feedback.stop();
            feedback.triggered();
            compare(scene.pendingLaunch, request);
            verify(feedback.running);
            compare(scene.islandNotice, "‘테스트 앱 3’ 여는 중…");
            scene.retryLaunch(request);
            compare(retries, 0);
            scene.appLauncher.pendingProfiles = [];
            feedback.stop();
            scene.appLauncher.profileLaunchAccepted("test.app4");
            verify(!feedback.running, "unrelated handoff does not reset this app's feedback");
            scene.appLauncher.profileLaunchAccepted(id);
            verify(feedback.running, "matching handoff starts a fresh observation interval");
            feedback.stop();
            feedback.triggered();
            compare(scene.pendingLaunch, null);
            verify(scene.islandNotice.includes("창을 확인하지 못했습니다"));
            scene.retryLaunch(request);
            compare(retries, 1);
        }
        function test_unknown_profile_outcome_has_no_retry_and_preserves_other_request() {
            scene.taskMonitor = tasks;
            const id = "test.app3";
            const feedback = part("dockLaunchFeedback");
            scene.trackLaunch(id, "테스트 앱 3", () => {});
            scene.appLauncher.pendingProfiles = [id];
            scene.appLauncher.launchOutcomeUnknown(id, "테스트 앱 3");
            compare(scene.pendingLaunch, null);
            verify(!feedback.running);
            verify(scene.islandNotice.includes("실행 여부를 확인하지 못했습니다"));
            compare(scene.islandNoticeAction, null);
            verify(!scene.trackLaunch(id, "테스트 앱 3"), "an old helper is still draining");
            scene.trackLaunch("test.app4", "테스트 앱 4", () => {});
            scene.appLauncher.launchOutcomeUnknown(id, "테스트 앱 3");
            compare(scene.pendingLaunch.desktopId, "test.app4");
            verify(feedback.running);
            compare(scene.islandNoticeAction, null);
        }
        function test_successful_profile_waits_for_window_before_offering_retry() {
            const id = "test.app3";
            const feedback = part("dockLaunchFeedback");
            scene.trackLaunch(id, "테스트 앱 3");
            scene.appLauncher.awaitingProfiles = [id];
            scene.appLauncher.profileLaunchAccepted(id);
            verify(scene.islandNotice.includes("창을 기다리는 중"));
            feedback.stop();
            feedback.triggered();
            verify(scene.pendingLaunch !== null);
            compare(scene.islandNoticeAction, null);
            verify(feedback.running);
            scene.appLauncher.awaitingProfiles = [];
            feedback.stop();
            feedback.triggered();
            compare(scene.pendingLaunch, null);
            verify(scene.islandNotice.includes("창을 확인하지 못했습니다"));
            verify(scene.islandNoticeAction !== null);
        }
        function test_duplicate_profile_request_without_local_observation_shows_no_retry() {
            scene.appLauncher.pendingProfiles = ["test.app3"];
            verify(!scene.trackLaunch("test.app3", "테스트 앱 3"));
            compare(scene.pendingLaunch, null);
            verify(scene.islandNotice.includes("실행 준비 중"));
            compare(scene.islandNoticeAction, null);
            verify(!part("dockLaunchFeedback").running);
            scene.appLauncher.pendingProfiles = [];
        }
        function test_profile_failure_keeps_other_app_feedback() {
            scene.taskMonitor = tasks;
            scene.trackLaunch("test.app3", "테스트 앱 3");
            const retry = () => {};
            scene.trackLaunch("test.app4", "테스트 앱 4", retry);
            const timer = part("dockLaunchFeedback");
            scene.appLauncher.launchFailed("test.app3", "테스트 앱 3", "실행 실패");
            compare(scene.pendingLaunch.id, "test.app4");
            compare(scene.pendingLaunch.retry, retry);
            verify(timer.running);
            compare(scene.islandNotice, "‘테스트 앱 3’: 실행 실패");
            tasks.appCounts = {"test.app4":1};
            compare(scene.pendingLaunch, null);
            verify(!timer.running);
            scene.trackLaunch("test.app5", "테스트 앱 5", retry);
            scene.appLauncher.launchFailed("TEST.APP5", "별개의 앱", "다른 앱 실패");
            compare(scene.pendingLaunch.desktopId, "test.app5", "case-distinct desktop IDs remain separate");
            scene.appLauncher.launchFailed("test.app5", "테스트 앱 5", "실행 실패");
            compare(scene.pendingLaunch, null);
            verify(!timer.running);
            compare(scene.islandNotice, "‘테스트 앱 5’: 실행 실패");
            compare(scene.islandNoticeAction.name, "‘테스트 앱 5’ 실행 다시 시도");
        }
        // C23: a full dock says so instead of ignoring the request.
        function test_pinning_a_ninth_app_explains_the_limit() {
            testTheme.pinnedApps = ["test.app0", "test.app1", "test.app2", "test.app3",
                                    "test.app4", "test.app5", "test.app6", "test.app7"];
            scene.togglePinned({id: "test.app9", name: "테스트 앱 9"});
            compare(testTheme.pinnedApps.length, 8);
            testTheme.pinnedApps = [];
            verify(scene.islandNotice.indexOf("여덟 개") >= 0);
        }
        function test_uninstalled_pin_does_not_hold_a_dock_place() {
            const installed = {};
            for (let i = 0; i < 10; ++i)
                if (i !== 3) installed["test.app" + i] = {id: "test.app" + i, name: "테스트 앱 " + i};
            Artwork.AppIcons.entries = installed;
            testTheme.pinnedApps = ["test.app0", "test.app1", "test.app2", "test.app3",
                                    "test.app4", "test.app5", "test.app6", "test.app7"];
            scene.islandNotice = "";
            scene.togglePinned(installed["test.app9"]);
            const pins = testTheme.pinnedApps;
            Artwork.AppIcons.entries = ({});
            testTheme.pinnedApps = [];
            compare(pins, ["test.app0", "test.app1", "test.app2", "test.app4",
                           "test.app5", "test.app6", "test.app7", "test.app9"]);
            compare(scene.islandNotice.indexOf("여덟 개"), -1);
        }
        function test_case_distinct_pins_keep_separate_delegates_and_order() {
            const upper = {id: "Test.Editor", name: "Upper"};
            const lower = {id: "test.editor", name: "Lower"};
            testTheme.pinnedApps = [upper.id, lower.id];
            try {
                scene.pinnedEntries = [
                    {entry: upper, running: "", pinned: true},
                    {entry: lower, running: "", pinned: true}
                ];
                tryVerify(() => !!findChild(scene, "pinned-Test.Editor") && !!findChild(scene, "pinned-test.editor"));
                verify(scene.movePinned(lower, -1));
                compare(testTheme.pinnedApps.join(","), "test.editor,Test.Editor");
                scene.togglePinned(upper);
                compare(testTheme.pinnedApps.join(","), "test.editor");
            } finally {
                testTheme.pinnedApps = [];
            }
        }
    }
}
