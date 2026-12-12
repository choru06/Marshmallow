// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell

Item {
    id: root
    width: 800
    height: 800

    QtObject {
        id: testTheme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property color stroke: "#d4b4bd"
        property bool isDark: false
        property bool highContrast: false
        property string pressResponse: "classic"
        property string graphicsQuality: "balanced"
        property bool motionEnabled: false
        property bool fades: false
        property bool reducedMotion: false
        property string motionBase: "house"
        property string motionDessert: "marshmallow"
        property var motionOverrides: ({})
        property real motionStrength: 1
        property real travel: 0
        property int radius: 16
        property var surfaceRadii: ({})
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        property var recentApps: []
        property var pinnedApps: []
        property bool styleApps: false
        property bool settingsLoaded: true
        property var favoriteFolders: []
        property bool touchGesturesEnabled: true
        property string flavour: "Strawberry"
        property var flavours: []
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? ms : 0; }
        function setOption(name, value) { testTheme[name] = value; }
    }
    QtObject {
        id: scene
        property var theme: testTheme
        property string page: "apps"
        property string initialQuery: ""
        property var runningIds: []
        property bool standaloneMonitor: false
        property bool exactAppIds: false
        property string actionMessage: ""
        property var notify: null
        property bool captureReady: false
        // ScreenShell's output-wide launcher; null runs the page's own.
        property var appLauncher: null
        function openPage(next) { page = next; }
        function openFavoriteFolder(path) { return true; }
    }
    QtObject {
        id: sharedLauncher
        property int launches: 0
        property string lastId: ""
        function launch(entry, enabled, flavour) { launches += 1; lastId = entry.id; }
    }
    Component {
        id: launcherComponent
        Shell.Launcher { anchors.fill: parent; anchors.margins: 16; stateModel: scene }
    }
    Component { id: koreanFixture; KoreanWrapFixture {} }

    TestCase {
        name: "LauncherTouch"
        when: windowShown
        property var launcher: null

        function catalog() {
            const result = [];
            for (let i = 0; i < 40; ++i)
                result.push({id: "test.app" + i, name: (i < 10 ? "0" : "") + i + " 앱",
                    genericName: "", keywords: [], categories: [i % 2 ? "Graphics" : "Office"], noDisplay: false});
            return result;
        }
        function init() {
            root.width = 800;
            root.height = 800;
            testTheme.pinnedApps = [];
            testTheme.favoriteFolders = [];
            testTheme.highContrast = false;
            testTheme.pressResponse = "classic";
            testTheme.graphicsQuality = "balanced";
            scene.standaloneMonitor = false;
            scene.exactAppIds = false;
            scene.runningIds = [];
            testTheme.recentApps = [];
            testTheme.motionEnabled = false;
            testTheme.reducedMotion = false;
            testTheme.motionBase = "house";
            testTheme.motionDessert = "marshmallow";
            testTheme.motionOverrides = ({});
            testTheme.travel = 0;
            testTheme.fades = false;
            testTheme.touchGesturesEnabled = true;
            scene.page = "apps";
            scene.appLauncher = null;
            sharedLauncher.launches = 0;
            DesktopEntries.applications = {values: catalog()};
            launcher = createTemporaryObject(launcherComponent, root);
            verify(launcher !== null);
            waitForRendering(launcher);
        }
        function cleanup() {
            if (launcher) launcher.destroy();
            launcher = null;
            wait(0);
        }
        function part(name) {
            const found = findChild(launcher, name);
            verify(found !== null, name + " exists");
            return found;
        }
        function drag(item, x, y, dx, dy) {
            mousePress(item, x, y);
            for (let step = 1; step <= 8; ++step)
                mouseMove(item, x + dx * step / 8, y + dy * step / 8, 24);
            mouseRelease(item, x + dx, y + dy);
            wait(0);
        }
        function touchDrag(item, x, y, dx, dy, settleBeforeRelease) {
            const finger = touchEvent(item);
            finger.press(0, item, x, y).commit();
            for (let step = 1; step <= 8; ++step) {
                finger.move(0, item, x + dx * step / 8, y + dy * step / 8).commit();
                wait(24);
            }
            if (settleBeforeRelease) wait(180);
            finger.release(0, item, x + dx, y + dy).commit();
            wait(0);
        }
        function finishScoped(result) {
            const request = part("launcherScopedRequest");
            const worker = findChild(request, "bridgeWorker");
            verify(worker.running);
            worker.stdout.text = JSON.stringify(result);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !request.running);
        }
        function test_scoped_document_open_revalidates_current_action_and_uri() {
            const folder = "/home/user/Assets", token = "a".repeat(64);
            const row = {root:folder,path:folder+"/model #%.blend",kind:"file",openToken:token};
            testTheme.favoriteFolders = [folder];
            part("appSearch").text = "파일 검색: model";
            launcher.scopedRows = [row];
            let opened = "";
            launcher.openScopedUri = uri => {opened = uri; return true;};
            verify(launcher.toggleScopedActions(Object.assign({},row),launcher.scopedGeneration,launcher.scopedQuery));
            const selected = launcher.scopedRows[0];
            const open = part("launcherScoped_open_0");
            tryVerify(() => open.visible && open.enabled && open.width >= 48 && open.height >= 48);
            open.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            const worker = findChild(part("launcherScopedRequest"),"bridgeWorker");
            compare(worker.command.slice(-4),["open-result",folder,row.path,token]);
            const reply = {path:row.path,openToken:token,uri:"file:///home/user/Assets/model%20%23%25.blend"};
            finishScoped({ok:true,value:Object.assign({},reply,{openToken:"b".repeat(64)})});
            compare(opened, "");
            verify(launcher.runScopedQuick("open",selected,launcher.scopedActionEpoch));
            finishScoped({ok:true,value:Object.assign({},reply,{uri:"file:///tmp/other.blend"})});
            compare(opened, "");
            verify(launcher.runScopedQuick("open",selected,launcher.scopedActionEpoch));
            launcher.closeScopedActions();
            finishScoped({ok:true,value:reply});
            compare(opened, "");
            verify(launcher.toggleScopedActions(selected,launcher.scopedGeneration,launcher.scopedQuery));
            verify(launcher.runScopedQuick("open",Object.assign({},selected),launcher.scopedActionEpoch));
            finishScoped({ok:true,value:reply});
            compare(opened, reply.uri);
            compare(scene.page, "");
        }
        function test_browse_skips_unused_search_and_pin_artwork() {
            compare(findChild(launcher, "launcherEmptyMascot"), null);
            compare(findChild(launcher, "launcherRecentRetry"), null);
            compare(findChild(launcher, "launcherScopedRetry"), null);
            const mark = part("appPinnedMark-0");
            compare(findChild(mark, "shellGlyphImage"), null);
            testTheme.pinnedApps = ["test.app0"];
            tryVerify(() => mark.visible && !!findChild(mark, "shellGlyphImage"));
            part("appSearch").text = "zzqqxx";
            tryVerify(() => part("launcherEmptyMascot").presentationActive);
        }
        function test_settings_rows_never_construct_file_controls() {
            launcher.setSearchScope("settings", "");
            verify(launcher.actions.length > 20);
            verify(part("quickAction-0").visible);
            compare(findChild(launcher, "launcherScopedActions-0"), null);
            compare(findChild(launcher, "launcherScoped_copy_0"), null);
            compare(findChild(launcher, "launcherScopedPreviewImage-0"), null);
        }
        function test_plain_faces_keep_first_contact_focus_and_custom_motion() {
            testTheme.motionEnabled = true;
            testTheme.travel = 12;
            testTheme.pressResponse = "tilt";
            testTheme.motionOverrides = {pressRipple: 1};
            const tile = part("appTile-4");
            const grid = part("appGrid");
            const face = tile.background;
            const pull = findChild(face, "pressPointerPull");
            verify(!!pull);
            compare(findChild(face, "pressTactileRim"), null, "transparent tiles never paint an opaque rim");
            const finger = touchEvent(tile);
            finger.press(0, tile, 22, 65).commit();
            try {
                compare(grid.interactionLocks, 1);
                verify(Math.abs(pull.contactPosition.x * tile.width - 22) < 1);
                verify(face.rippleRunning);
                tryVerify(() => face.responseRotation < 0);
                testTheme.reducedMotion = true;
                compare(face.responseRotation, 0);
                compare(face.rippleRunning, false);
            } finally {
                finger.release(0, tile, -32, 65).commit();
            }
            tryCompare(grid, "interactionLocks", 0);
            const options = part("appOptions-4");
            options.forceActiveFocus(Qt.TabFocusReason);
            testTheme.highContrast = true;
            compare(options.background.border.width, 2);
            const ring = findChild(options.background, "pressFocusRing");
            verify(ring.visible);
            compare(ring.border.width, 3);
            compare(ring.radius, options.background.radius + 3);
        }
        function test_tile_and_menu_curves_follow_the_theme() {
            const tile = part("appTile-0");
            const options = part("appOptions-0");
            const menu = part("appContextMenu");
            try {
                testTheme.radius = 18;
                compare(tile.background.radius, 18);
                compare(options.background.radius, options.height / 2);
                testTheme.recentApps = ["test.app0"];
                waitForRendering(launcher);
                compare(part("recentApp-0").background.radius, 18 - 8);
                mouseClick(options);
                tryCompare(menu, "opened", true);
                compare(menu.background.radius, 18);
                compare(part("openAppAction").background.radius, 18 - menu.padding);
                menu.close();
                tryCompare(menu, "visible", false);
                testTheme.surfaceRadii = {control: 10};
                compare(part("category-1").curve, 10);
                compare(options.background.radius, 24);
            } finally {
                testTheme.radius = 16;
                testTheme.surfaceRadii = {};
            }
        }
        function test_catalog_is_shared_and_invalidates_when_applications_change() {
            const before = launcher.searchIndex;
            const beforeRanking = launcher.ranking;
            const beforeEntries = launcher.entries;
            launcher.destroy();
            wait(0);
            launcher = createTemporaryObject(launcherComponent, root);
            verify(launcher !== null);
            verify(launcher.searchIndex === before, "closing and reopening must reuse the index");
            verify(launcher.ranking === beforeRanking, "reopening must reuse the default ranking");
            verify(launcher.entries === beforeEntries);

            DesktopEntries.applications = {values: [{id: "replacement", name: "Replacement", keywords: [], categories: []}]};
            tryVerify(() => launcher.searchIndex !== before);
            tryVerify(() => launcher.entries.length === 1);
            compare(launcher.entries[0].id, "replacement");
        }
        function test_browsing_reuses_the_grid_model_after_category_and_search_round_trips() {
            const all = launcher.entries;
            launcher.category = "Office";
            const office = launcher.entries;
            compare(office.length, 20);
            launcher.replaceSearch("01 앱");
            compare(launcher.entries[0].id, "test.app1");
            launcher.clearSearch();
            verify(launcher.entries === office);
            launcher.category = "";
            verify(launcher.entries === all);
            compare(launcher.entries.length, 40);
        }
        function test_running_marker_rejects_colliding_desktop_ids() {
            const upper = {id:"Editor", name:"Editor Upper", startupClass:"upper-alias", categories:[]};
            const lower = {id:"editor", name:"Editor Lower", startupClass:"lower-alias", categories:[]};
            DesktopEntries.applications = {values:[upper,lower]};
            tryVerify(()=>launcher.entries.length===2);
            scene.runningIds = ["EDITOR"];
            wait(0);
            compare(launcher.runningId(upper),"");
            compare(launcher.runningId(lower),"");
            scene.runningIds = ["EDITOR","UPPER-ALIAS","LOWER-ALIAS"];
            tryVerify(()=>launcher.runningId(upper)==="UPPER-ALIAS");
            compare(launcher.runningId(lower),"LOWER-ALIAS");
        }
        function test_shelf_preserves_icon_menu_and_running_state() {
            const grid = part("appGrid");
            const tile = part("appTile-0");
            const plate = part("appShelf-0");
            const icon = part("appShelfIcon-0");
            const menu = part("appOptions-0");
            const running = part("appRunningMark-0");
            const pin = part("appPinnedMark-0");
            const originalSource = icon.source;
            const originalCellHeight = grid.cellHeight;
            const originalTileSize = Qt.size(tile.width, tile.height);
            verify(plate.visible);
            verify(!running.visible && !pin.visible);
            compare(icon.width, 56);
            verify(menu.width >= 48 && menu.height >= 48);
            verify(icon.mapToItem(tile, icon.width, 0).x <= menu.x - 4);
            scene.runningIds = ["TEST.APP0"];
            tryVerify(() => running.visible && tile.running);
            verify(tile.Accessible.description.includes("실행 중"));
            testTheme.pinnedApps = ["test.app0"];
            tryVerify(() => pin.visible);
            verify(pin.mapToItem(tile, pin.width, 0).x <= menu.x);
            compare(icon.source, originalSource);
            compare(grid.cellHeight, originalCellHeight);
            compare(Qt.size(tile.width, tile.height), originalTileSize);
            testTheme.graphicsQuality = "simple";
            tryCompare(plate, "visible", false);
            verify(running.visible && pin.visible);
            testTheme.graphicsQuality = "balanced";
            tryCompare(plate, "visible", true);
            testTheme.highContrast = true;
            tryCompare(plate, "visible", false);
            verify(running.visible);
            testTheme.reducedMotion = true;
            scene.runningIds = [];
            tryCompare(running, "visible", false);
            verify(!tile.Accessible.description.includes("실행 중"));
            compare(scene.page, "apps");
            compare(launcher.appLauncher.launches, 0);
        }
        function test_tap_launches_but_options_only_opens_menu() {
            mouseClick(part("appOptions-0"));
            tryCompare(part("appContextMenu"), "opened", true);
            compare(scene.page, "apps");
            compare(testTheme.pinnedApps.length, 0);
            keyClick(Qt.Key_Escape);
            tryCompare(part("appContextMenu"), "visible", false);
            mouseClick(part("appTile-0"), 35, 55);
            compare(scene.page, "");
            compare(testTheme.recentApps[0], "test.app0");
        }
        function test_semantic_select_launches_focused_tile_exactly_once() {
            const tile = part("appTile-0");
            tile.forceActiveFocus(Qt.TabFocusReason);
            tryCompare(tile, "activeFocus", true);
            keyClick(Qt.Key_Select);
            compare(launcher.appLauncher.launches, 1);
            compare(scene.page, "");
        }
        function test_search_scope_requires_matching_press_and_supports_select() {
            const scope = part("searchScopeControl");
            scope.forceActiveFocus(Qt.TabFocusReason);
            tryCompare(scope, "activeFocus", true);
            keyRelease(Qt.Key_Select);
            verify(!scope.popup.visible);
            keyClick(Qt.Key_Select);
            tryCompare(scope.popup, "visible", true);
            keyClick(Qt.Key_Escape);
            tryCompare(scope.popup, "visible", false);
        }
        function test_launches_go_through_the_scene_launcher_that_outlives_the_page() {
            compare(launcher.appLauncher.launches, 0, "standalone, the page has its own launcher");
            mouseClick(part("appTile-1"), 35, 55);
            compare(launcher.appLauncher.launches, 1);
            scene.page = "apps";
            scene.appLauncher = sharedLauncher;
            compare(launcher.appLauncher, sharedLauncher);
            mouseClick(part("appTile-0"), 35, 55);
            compare(sharedLauncher.launches, 1, "the scene's launcher runs the launch");
            compare(sharedLauncher.lastId, "test.app0");
            compare(scene.page, "", "the sheet still closes at once");
        }
        function test_long_press_requires_an_explicit_pin_action() {
            const tile = part("appTile-0");
            mousePress(tile, 35, 55);
            tryCompare(part("appContextMenu"), "opened", true, 1500);
            mouseRelease(tile, 35, 55);
            compare(testTheme.pinnedApps.length, 0, "holding never mutates the dock");
            compare(scene.page, "apps", "holding never launches an app");
            mouseClick(part("pinAppAction"));
            compare(testTheme.pinnedApps[0], "test.app0");
        }
        function test_touch_hold_opens_the_same_menu_without_launching() {
            const tile = part("appTile-0");
            const finger = touchEvent(tile);
            finger.press(0, tile, 35, 55).commit();
            tryCompare(part("appContextMenu"), "opened", true, 1500);
            finger.release(0, tile, 35, 55).commit();
            compare(scene.page, "apps");
            compare(testTheme.pinnedApps.length, 0);
            const pin = part("pinAppAction");
            const tap = touchEvent(pin);
            tap.press(0, pin, pin.width / 2, pin.height / 2).commit();
            tap.release(0, pin, pin.width / 2, pin.height / 2).commit();
            compare(testTheme.pinnedApps[0], "test.app0");
        }
        function test_resting_on_a_tile_holds_the_grid_and_the_category() {
            testTheme.motionEnabled = true;
            testTheme.travel = 12;
            wait(50);
            launcher.finishMotion();
            const grid = part("appGrid");
            const tile = part("appTile-4");
            const pull = findChild(tile, "pressPointerPull");
            verify(pull !== null);
            const start = tile.mapToItem(root, tile.width / 2, tile.height / 2);
            const finger = touchEvent(root);
            finger.press(0, root, start.x, start.y).commit();
            compare(grid.interactionLocks, 1);
            compare(grid.interactive, true, "a drag that starts at once would still scroll");
            tryCompare(grid, "interactive", false, 400);
            // Up, then sideways: neither the list nor the category moves.
            for (let step = 1; step <= 5; ++step) {
                finger.move(0, root, start.x, start.y - step * 24).commit();
                wait(16);
            }
            for (let step = 1; step <= 6; ++step) {
                finger.move(0, root, start.x - step * 30, start.y - 120).commit();
                wait(16);
            }
            compare(grid.contentY, grid.originY);
            compare(part("categorySwipe").active, false);
            compare(grid.interactionLocks, 1, "still held after sliding off the tile");
            verify(pull.offset.x < 0 && pull.offset.y < 0, "the tile leans after the finger");
            verify(Math.hypot(pull.offset.x, pull.offset.y) <= 6.001);
            finger.release(0, root, start.x - 180, start.y - 120).commit();
            tryCompare(grid, "interactionLocks", 0);
            compare(grid.interactive, true);
            compare(launcher.category, "");
            compare(scene.page, "apps", "letting go elsewhere launches nothing");
            compare(part("appContextMenu").visible, false);
            // The grid scrolls again with the next quick drag.
            touchDrag(grid, grid.width * 0.45, 240, 4, -180, true);
            verify(grid.contentY > 20);
            tryCompare(grid, "moving", false, 3000);
        }
        function test_resting_on_a_recent_app_a_chip_or_a_result_holds_its_list() {
            root.width = 360;
            testTheme.recentApps = ["test.app0", "test.app1", "test.app2", "test.app3", "test.app4", "test.app5", "test.app6"];
            waitForRendering(launcher);
            for (const [control, list] of [["recentApp-1", "recentAppsScroll"], ["category-1", "categoryStrip"]]) {
                const view = part(list);
                const item = part(control);
                const start = item.mapToItem(root, item.width / 2, item.height / 2);
                const finger = touchEvent(root);
                finger.press(0, root, start.x, start.y).commit();
                compare(view.interactionLocks, 1, control);
                tryCompare(view, "interactive", false, 400);
                const before = view.contentX;
                for (let step = 1; step <= 5; ++step) {
                    finger.move(0, root, start.x - step * 24, start.y).commit();
                    wait(16);
                }
                compare(view.contentX, before, list + " stays still");
                finger.release(0, root, start.x - 120, start.y).commit();
                tryCompare(view, "interactionLocks", 0);
                compare(view.interactive, true);
            }
            compare(scene.page, "apps");
            compare(launcher.category, "");
            // A drag that starts at once still scrolls the same strip.
            const recent = part("recentAppsScroll");
            touchDrag(recent, recent.width - 30, recent.height / 2, -150, 2, true);
            verify(recent.contentX > 20, "recents still scroll under a moving finger");
            tryCompare(recent, "moving", false, 3000);
            compare(recent.interactionLocks, 0);
        }
        function test_keyboard_menu_restores_focus_and_honors_pin_limit() {
            const tile = part("appTile-0");
            tile.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_F10, Qt.ShiftModifier);
            tryCompare(part("appContextMenu"), "opened", true);
            keyClick(Qt.Key_Escape);
            tryCompare(tile, "activeFocus", true);
            testTheme.pinnedApps = ["a", "b", "c", "d", "e", "f", "g", "h"];
            keyClick(Qt.Key_Menu);
            tryCompare(part("appContextMenu"), "opened", true);
            compare(part("pinAppAction").enabled, false);
            compare(scene.page, "apps");
        }
        function test_horizontal_swipe_changes_category_without_launching() {
            const frame = part("appGridFrame");
            drag(frame, frame.width * 0.7, 100, -180, 6);
            compare(launcher.category, "Office");
            compare(scene.page, "apps");
            compare(testTheme.pinnedApps.length, 0);
            drag(frame, frame.width * 0.35, 100, 180, 6);
            compare(launcher.category, "");
            drag(frame, frame.width * 0.35, 100, 180, 6);
            compare(launcher.category, "", "first category does not wrap");
        }
        function test_vertical_scroll_does_not_change_category_or_open_menu() {
            const grid = part("appGrid");
            drag(grid, grid.width * 0.45, 240, 5, -180);
            compare(launcher.category, "");
            verify(grid.contentY > 20, "grid scrolls vertically");
            compare(part("appContextMenu").visible, false);
            compare(scene.page, "apps");
        }
        function test_touch_swipe_and_scroll_keep_distinct_intents() {
            root.height = 640;
            waitForRendering(launcher);
            const frame = part("appGridFrame");
            touchDrag(frame, frame.width * 0.7, 100, -180, 4, true);
            compare(launcher.category, "Office");
            compare(scene.page, "apps");
            const grid = part("appGrid");
            tryCompare(grid,"moving",false,3000);
            waitForRendering(grid);
            // This tests directional ownership, not native fling inertia.
            // Hold at the endpoint before release so Qt does not schedule
            // an unrelated Flickable coast while its gesture is finishing.
            touchDrag(grid, grid.width * 0.45, 240, 4, -180, true);
            compare(launcher.category, "Office");
            verify(grid.contentY > 20, "a finger can still scroll apps vertically");
            compare(part("appContextMenu").visible, false);
            // Do not destroy the fixture while Qt's native Flickable driver
            // is completing the touch scroll. Test the actual settled state.
            tryCompare(grid,"moving",false,3000);
        }
        function test_category_keys_preview_without_changing_the_filter_and_reveal_the_ring() {
            root.width = 360;
            const strip = part("categoryStrip");
            const first = part("category-0");
            const last = part("category-8");
            waitForRendering(strip);
            first.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_End);
            compare(last.activeFocus, true);
            compare(launcher.category, "");
            const ring = findChild(last.background, "pressFocusRing");
            verify(!!ring);
            verify(ring.visible && ring.mapToItem(strip, ring.width, 0).x <= strip.width);
            keyClick(Qt.Key_Home);
            compare(first.activeFocus, true);
            keyClick(Qt.Key_Right);
            compare(part("category-1").activeFocus, true);
            keyClick(Qt.Key_Return);
            tryCompare(launcher, "category", "Office");
            keyClick(Qt.Key_Down);
            tryCompare(part("appTile-0"), "activeFocus", true);
            compare(launcher.entries.length, 20);
        }
        function test_category_chips_follow_a_swipe_to_the_last_category() {
            root.width = 360;
            waitForRendering(launcher);
            launcher.chooseCategory(8, 1);
            wait(0);
            compare(launcher.category, "Settings");
            const strip = part("categoryStrip");
            const last = part("category-8");
            verify(strip.contentX > 0, "the chosen chip is scrolled into view");
            verify(last.x - strip.contentX >= 0 && last.x + last.width - strip.contentX <= strip.width + 1);
            const frame = part("appGridFrame");
            touchDrag(frame, frame.width * 0.7, 100, -180, 0);
            compare(launcher.category, "Settings", "last category does not wrap");
        }
        function test_turning_off_gestures_cancels_a_drag_and_preserves_menus() {
            const frame = part("appGridFrame");
            const finger = touchEvent(frame);
            const x = frame.width * 0.7;
            finger.press(0, frame, x, 100).commit();
            finger.move(0, frame, x - 40, 100).commit();
            finger.move(0, frame, x - 100, 100).commit();
            testTheme.touchGesturesEnabled = false;
            finger.release(0, frame, x - 180, 100).commit();
            compare(launcher.category, "");
            compare(part("categorySwipe").translation, 0);
            mouseClick(part("appOptions-0"));
            tryCompare(part("appContextMenu"), "opened", true, 1000);
        }
        function test_search_drag_does_not_change_category() {
            const search = part("appSearch");
            search.text = "example selection";
            drag(search, 180, 28, -90, 0);
            compare(launcher.category, "");
        }
        function test_reduced_motion_keeps_category_swipes_functional() {
            testTheme.motionEnabled = true;
            testTheme.travel = 0;
            const frame = part("appGridFrame");
            drag(frame, frame.width * 0.7, 100, -180, 0);
            compare(launcher.category, "Office");
            compare(frame.settleOffset, 0);
        }
        function test_reduced_motion_interrupts_the_category_slide() {
            testTheme.motionEnabled = true;
            testTheme.travel = 12;
            launcher.chooseCategory(1, 1);
            const frame = part("appGridFrame");
            testTheme.travel = 0;
            compare(frame.settleOffset, 0);
            wait(50);
            compare(frame.settleOffset, 0, "the grouped animation cannot resume writing the offset");
            testTheme.motionEnabled = false;
            compare(frame.opacity, 1);
        }
        function test_motion_quick_actions_open_the_recipe_page() {
            const search = part("appSearch");
            for (const query of ["모션", "움직임", "디저트", "motion"]) {
                scene.page = "apps";
                search.text = query;
                compare(launcher.actions.length, 1);
                launcher.actions[0].run();
                compare(scene.page, "motion");
            }
        }
        function test_stagger_is_bounded_to_visible_items_and_stops_on_setting_change() {
            testTheme.motionEnabled = true;
            testTheme.fades = true;
            testTheme.travel = 12;
            testTheme.motionOverrides = ({stagger: 60});
            const grid = part("appGrid");
            launcher.beginAppearance();
            let animated = 0;
            for (let index = 0; index < grid.count; ++index) {
                const cell = grid.itemAtIndex(index);
                if (!cell) continue;
                if (cell.appearing) {
                    animated++;
                    verify(cell.y < grid.contentY + grid.height && cell.y + cell.height > grid.contentY);
                    verify(cell.appearanceDelay <= 180, "stagger has a fixed total wait bound");
                }
            }
            verify(animated > 1 && animated <= 12, "only a small visible batch animates");
            testTheme.reducedMotion = true;
            for (let index = 0; index < grid.count; ++index) {
                const cell = grid.itemAtIndex(index);
                if (!cell) continue;
                compare(cell.appearing, false);
                compare(cell.appearance, 1);
                compare(cell.appearanceOpacity, 1);
            }
            wait(250);
            compare(grid.itemAtIndex(0).appearance, 1, "a queued stagger cannot resume after reduction");
        }
        function test_search_settles_arrivals_before_keyboard_launch() {
            testTheme.motionEnabled = true;
            testTheme.fades = true;
            testTheme.travel = 12;
            testTheme.motionOverrides = ({stagger: 60});
            launcher.beginAppearance();
            const search = part("appSearch");
            const grid = part("appGrid");
            verify(grid.itemAtIndex(0).appearing);
            search.text = "00 앱";
            tryCompare(grid, "count", 1);
            waitForRendering(launcher);
            const cell = grid.itemAtIndex(0);
            compare(cell.appearing, false);
            compare(cell.appearance, 1);
            compare(cell.appearanceOpacity, 1);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryVerify(() => part("appTile-0").activeFocus);
            keyClick(Qt.Key_Return);
            compare(scene.page, "");
            compare(testTheme.recentApps[0], "test.app0");
        }
        function test_legacy_fade_recipe_has_spatial_entry_and_reduced_motion_settles() {
            testTheme.motionEnabled = true;
            testTheme.fades = true;
            testTheme.travel = 12;
            testTheme.motionOverrides = ({entryStyle: "fade"});
            launcher.chooseCategory(1, 1);
            const frame = part("appGridFrame");
            const grid = part("appGrid");
            compare(launcher.enteringSpatial, true);
            verify(frame.settleOffset > 0);
            verify(frame.settleY > 0);
            verify(frame.settleScale < 1);
            testTheme.reducedMotion = true;
            compare(launcher.enteringSpatial, false);
            compare(frame.settleOffset, 0);
            compare(frame.settleY, 0);
            compare(frame.settleScale, 1);
            wait(0);
            compare(grid.itemAtIndex(0).appearance, 1);
            tryCompare(grid.itemAtIndex(0), "appearanceOpacity", 1, 500);
        }
        function test_touch_settles_appearance_and_category_preview_tracks_immediately() {
            testTheme.motionEnabled = true;
            testTheme.travel = 12;
            testTheme.motionDessert = "jelly";
            launcher.beginAppearance();
            const frame = part("appGridFrame");
            const grid = part("appGrid");
            const finger = touchEvent(frame);
            finger.press(0, frame, 280, 100).commit();
            compare(grid.itemAtIndex(0).appearing, false);
            finger.move(0, frame, 240, 100).commit();
            wait(100);
            finger.move(0, frame, 200, 100).commit();
            wait(100);
            verify(Math.abs(frame.dragOffset + 20) < 1, "live drag has no animation lag");
            finger.release(0, frame, 200, 100).commit();
            tryCompare(frame, "dragOffset", 0, 1000);
            compare(launcher.category, "");
            compare(scene.page, "apps");
        }
        function test_rapid_category_selection_preserves_current_painted_pose() {
            testTheme.motionEnabled = true;
            testTheme.travel = 12;
            testTheme.fades = true;
            const frame = part("appGridFrame");
            const pose = part("launcherCategoryTransition");
            launcher.chooseCategory(1, 1);
            tryVerify(() => pose.running && frame.settleOffset > 0);
            const x = frame.settleOffset;
            const y = frame.settleY;
            const scale = frame.settleScale;
            launcher.chooseCategory(0, -1);
            fuzzyCompare(frame.settleOffset, x, 0.001);
            fuzzyCompare(frame.settleY, y, 0.001);
            fuzzyCompare(frame.settleScale, scale, 0.001);
            compare(launcher.category, "");
            tryCompare(pose, "running", false, 3000);
            compare(frame.settleOffset, 0);
            compare(frame.settleY, 0);
            compare(frame.settleScale, 1);
            compare(frame.opacity, 1);
        }
        function test_recipe_change_settles_category_and_visible_menu() {
            testTheme.motionEnabled = true;
            testTheme.travel = 12;
            testTheme.fades = true;
            testTheme.motionOverrides = ({entryStyle: "zoom"});
            launcher.chooseCategory(1, 1);
            const frame = part("appGridFrame");
            verify(frame.settleScale < 1);
            testTheme.motionDessert = "caramel";
            compare(frame.settleScale, 1);
            compare(frame.settleOffset, 0);
            compare(frame.settleY, 0);
            compare(frame.opacity, 1);
            mouseClick(part("appOptions-0"));
            const menu = part("appContextMenu");
            tryCompare(menu, "opened", true);
            testTheme.motionEnabled = false;
            compare(menu.opacity, 1);
            wait(300);
            compare(menu.opacity, 1);
        }
        function test_compact_search_reclaims_clear_space_and_recent_tray_leaves_a_grid_row() {
            root.width = 320;
            root.height = 480;
            const search = part("appSearch");
            const clear = part("clearLauncherSearch");
            const grid = part("appGrid");
            testTheme.recentApps = catalog().slice(0, 7).map(app => app.id);
            waitForRendering(launcher);
            verify(search.rightPadding < clear.width);
            verify(grid.height >= grid.cellHeight);
            const first = part("recentApp-0");
            verify(first.height >= 48 && first.width >= 48);
            const name = part("recentName-0");
            const icon = part("recentIcon-0");
            verify(name.mapToItem(icon, 0, 0).x >= icon.width);
            search.text = "한글";
            verify(clear.visible && search.rightPadding >= clear.width);
            mouseClick(clear);
            tryCompare(search, "text", "");
            tryCompare(part("recentAppsScroll"), "visible", true);
        }
        function test_recent_row_fits_with_gaps_and_shows_live_state() {
            testTheme.recentApps = catalog().slice(0, 6).map(app => app.id);
            const row = part("recentAppsScroll");
            waitForRendering(row);
            verify(row.contentWidth <= row.width);
            const last = part("recentApp-5");
            last.forceActiveFocus(Qt.TabFocusReason);
            compare(row.contentX, 0);
            const ring = findChild(last.background, "pressFocusRing");
            verify(!!ring);
            verify(ring.visible && ring.mapToItem(row, ring.width, 0).x <= row.width);
            const mark = part("recentRunningMark-5");
            compare(mark.visible, false);
            scene.runningIds = ["TEST.APP5"];
            tryCompare(mark, "visible", true);
            verify(last.Accessible.description.includes("실행 중"));
            testTheme.highContrast = true;
            compare(mark.visible, true);
            scene.runningIds = [];
            tryCompare(mark, "visible", false);
            compare(launcher.appLauncher.launches, 0);
        }
        function test_recent_keyboard_path_reveals_the_target_and_returns_to_search() {
            root.width = 360;
            testTheme.recentApps = catalog().slice(0, 7).map(app => app.id);
            const row = part("recentAppsScroll");
            const search = part("appSearch");
            waitForRendering(row);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(part("recentApp-0"), "activeFocus", true);
            keyClick(Qt.Key_Right);
            compare(part("recentApp-1").activeFocus, true);
            keyClick(Qt.Key_End);
            const last = part("recentApp-6");
            compare(last.activeFocus, true);
            verify(row.contentX > 0);
            const ring = findChild(last.background, "pressFocusRing");
            verify(!!ring);
            verify(ring.mapToItem(row, ring.width, 0).x <= row.width);
            keyClick(Qt.Key_Down);
            tryCompare(part("appTile-0"), "activeFocus", true);
            keyClick(Qt.Key_Up);
            compare(last.activeFocus, true);
            keyClick(Qt.Key_Home);
            compare(part("recentApp-0").activeFocus, true);
            compare(row.contentX, 0);
            keyClick(Qt.Key_Up);
            compare(search.activeFocus, true);
            search.text = "05 앱";
            keyClick(Qt.Key_Down);
            tryCompare(part("appTile-0"), "activeFocus", true);
            compare(launcher.appLauncher.launches, 0);
        }
        function test_recent_focus_stays_visible_when_height_changes() {
            root.width = 440;
            testTheme.recentApps = catalog().slice(0, 4).map(app => app.id);
            const row = part("recentAppsScroll");
            waitForRendering(row);
            verify(row.contentWidth <= row.width);
            const last = part("recentApp-3");
            last.forceActiveFocus(Qt.TabFocusReason);
            const ring = findChild(last.background, "pressFocusRing");
            verify(!!ring, "Object exists");
            root.height = 480;
            tryVerify(() => row.contentWidth > row.width);
            tryVerify(() => ring.visible && ring.mapToItem(row, 0, 0).x >= 0
                && ring.mapToItem(row, ring.width, 0).x <= row.width, 1000);
            compare(last.activeFocus, true);
        }
        function test_grid_paging_at_column_ends_data() {
            return [
                {tag: "first row", width: 360, index: 1, key: Qt.Key_PageUp},
                {tag: "last row", width: 360, index: 38, key: Qt.Key_PageDown},
                {tag: "partial last row", width: 520, index: 37, key: Qt.Key_PageDown}
            ];
        }
        function test_grid_paging_at_column_ends(data) {
            root.width = data.width;
            root.height = 640;
            const grid = part("appGrid");
            waitForRendering(grid);
            verify(launcher.focusEntry(data.index));
            const target = part("appTile-" + data.index);
            tryCompare(target, "activeFocus", true);
            keyClick(data.key);
            compare(target.activeFocus, true);
        }
        function test_grid_paging_keeps_column_and_can_jump_to_both_ends() {
            root.width = 360;
            root.height = 640;
            const grid = part("appGrid");
            waitForRendering(grid);
            const step = Math.floor(grid.height / grid.cellHeight) * grid.columns;
            verify(step >= grid.columns);
            launcher.focusEntry(1);
            keyClick(Qt.Key_PageDown);
            tryVerify(() => grid.currentItem && grid.currentItem.index === step + 1
                      && grid.currentItem.children[0].activeFocus);
            keyClick(Qt.Key_PageUp);
            tryCompare(part("appTile-1"), "activeFocus", true);
            keyClick(Qt.Key_End);
            tryVerify(() => grid.currentItem && grid.currentItem.index === 39
                      && grid.currentItem.children[0].activeFocus);
            keyClick(Qt.Key_Home);
            tryVerify(() => grid.currentItem && grid.currentItem.index === 0
                      && grid.currentItem.children[0].activeFocus);
            compare(launcher.appLauncher.launches, 0);
        }
        function test_large_korean_labels_fit_below_icons_in_both_sections() {
            const previous = testTheme.typeScale;
            const previousFamily = testTheme.fontFamily;
            const korean = createTemporaryObject(koreanFixture, root);
            tryCompare(korean, "ready", true);
            try {
                testTheme.fontFamily = korean.family;
                root.width = 360;
                testTheme.typeScale = {caption: 17, control: 20, body: 21};
                const apps = catalog();
                apps[0].name = "00 아주 긴 한글 문서 편집기와 파일 관리자";
                DesktopEntries.applications = {values: apps};
                testTheme.recentApps = ["test.app0", "test.app1"];
                waitForRendering(launcher);
                for (const names of [["appTile-0", "appName-0", "appShelfIcon-0"],
                                     ["recentApp-0", "recentName-0", "recentIcon-0"]]) {
                    const button = part(names[0]);
                    const label = part(names[1]);
                    const icon = part(names[2]);
                    compare(button.Accessible.name, apps[0].name);
                    compare(label.lineCount, 2);
                    verify(label.truncated);
                    verify(label.mapToItem(button, 0, label.paintedHeight).y <= button.height);
                    verify(Math.abs(label.mapToItem(icon, label.width / 2, 0).x - icon.width / 2) <= 1);
                }
                compare(launcher.appLauncher.launches, 0);
            } finally {
                testTheme.fontFamily = previousFamily;
                testTheme.typeScale = previous;
            }
        }
        function test_compact_recents_keep_touch_targets_and_scroll() {
            root.width = 360;
            testTheme.recentApps = ["test.app0", "test.app1", "test.app2", "test.app3", "test.app4", "test.app5", "test.app6"];
            waitForRendering(launcher);
            const recent = part("recentAppsScroll");
            verify(recent.contentWidth > recent.width, "recents can scroll instead of shrinking");
            for (let i = 0; i < 7; ++i)
                verify(part("recentApp-" + i).width >= 88, "recent apps retain a generous target");
            const options = part("appOptions-0");
            verify(options.width >= 48 && options.height >= 48);
        }
        function test_compact_context_menu_stays_inside_the_launcher() {
            root.width = 360;
            root.height = 480;
            waitForRendering(launcher);
            launcher.focusEntry(39);
            tryVerify(() => findChild(launcher, "appOptions-39") !== null);
            mouseClick(part("appOptions-39"));
            const menu = part("appContextMenu");
            tryCompare(menu, "opened", true);
            verify(menu.x >= 0 && menu.x + menu.width <= launcher.width, "menu fits horizontally");
            verify(menu.y >= 0 && menu.y + menu.height <= launcher.height, "menu fits vertically");
            verify(part("pinAppAction").height >= 48);
            root.width = 480;
            root.height = 360;
            tryCompare(menu, "visible", false, 1000, "rotation dismisses the old menu anchor");
        }
        function test_menu_exit_retains_presentation_and_blocks_actions() {
            testTheme.motionEnabled = true;
            testTheme.fades = true;
            testTheme.travel = 12;
            mouseClick(part("appOptions-0"));
            const menu = part("appContextMenu");
            const pose = part("launcherMenuTransition");
            tryCompare(pose, "running", false, 3000);
            verify(menu.opened);
            keyClick(Qt.Key_Escape);
            verify(!menu.presentationOpen);
            verify(!part("pinAppAction").enabled);
            verify(pose.running);
            tryCompare(menu, "visible", false, 3000);
            compare(testTheme.pinnedApps.length, 0);
            mouseClick(part("appOptions-0"));
            testTheme.reducedMotion = true;
            tryCompare(pose, "running", false);
            compare(menu.scale, 1);
            compare(menu.lift, 0);
            keyClick(Qt.Key_Escape);
            tryCompare(menu, "visible", false, 1000);
        }
        function test_menu_and_empty_state_pop_in_and_respect_reduced_motion() {
            testTheme.motionEnabled = true;
            testTheme.fades = true;
            testTheme.travel = 12;
            const menu = part("appContextMenu");
            mouseClick(part("appOptions-0"));
            verify(menu.scale < 1, "the menu grows in");
            verify(menu.lift < 0, "while sliding into place");
            tryCompare(menu, "scale", 1, 2000);
            tryCompare(menu, "y", menu.restY, 2000);
            keyClick(Qt.Key_Escape);
            tryCompare(menu, "visible", false);
            const search = part("appSearch");
            search.text = "zzqqxx";
            tryVerify(() => launcher.noResults);
            verify(launcher.emptyScale < 1);
            tryCompare(launcher, "emptyScale", 1, 2000);
            compare(launcher.emptyLift, 0);
            for (const off of ["reducedMotion", "motionEnabled"]) {
                search.text = "";
                testTheme[off] = off === "reducedMotion";
                mouseClick(part("appOptions-0"));
                compare(menu.scale, 1, off);
                compare(menu.y, menu.restY, off);
                keyClick(Qt.Key_Escape);
                tryCompare(menu, "visible", false);
                search.text = "zzqqxx";
                compare(launcher.emptyScale, 1, off);
                compare(launcher.emptyLift, 0, off);
                testTheme.reducedMotion = false;
            }
        }
        function test_case_distinct_apps_keep_running_and_pin_identity() {
            DesktopEntries.applications = {values: [
                {id: "Test.Editor", name: "Upper", keywords: [], categories: []},
                {id: "test.editor", name: "Lower", keywords: [], categories: []}
            ]};
            tryVerify(() => launcher.entries.length === 2);
            const upper = launcher.entries.find(e => e.id === "Test.Editor");
            const lower = launcher.entries.find(e => e.id === "test.editor");
            verify(!!upper && !!lower);
            scene.standaloneMonitor = true;
            scene.exactAppIds = true;
            scene.runningIds = ["test.editor"];
            tryVerify(() => launcher.runningId(upper) === "" && launcher.runningId(lower) === "test.editor");
            scene.exactAppIds = false;
            tryVerify(() => launcher.runningId(upper) === "" && launcher.runningId(lower) === "");
            scene.exactAppIds = true;
            scene.runningIds = ["TEST.EDITOR"];
            tryVerify(() => launcher.runningId(upper) === "" && launcher.runningId(lower) === "");
            testTheme.pinnedApps = [];
            launcher.togglePin(upper);
            launcher.togglePin(lower);
            compare(testTheme.pinnedApps.join(","), "Test.Editor,test.editor");
            launcher.togglePin(upper);
            compare(testTheme.pinnedApps.join(","), "test.editor");
            scene.standaloneMonitor = false;
            scene.exactAppIds = false;
        }
    }
}
