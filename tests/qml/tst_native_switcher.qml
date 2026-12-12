// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell
import "shell/standalone" as Standalone

Item {
    id: root
    width: 1024
    height: 720
    property var activated: []
    Shell.Config { id: testTheme }
    QtObject {
        id: output
        property int width: 320
        property int height: 240
    }
    QtObject {
        id: testMonitor
        property bool ready: true
        property bool canActivate: true
        property var snapshot: ({sessionEpoch: 1})
        property var windows: []
    }
    Component {
        id: component
        Standalone.NativeSwitcherFixture {
            targetScreen: output
            theme: testTheme
            monitor: testMonitor
            onActivateRequested: windowId => root.activated = root.activated.concat([windowId])
        }
    }
    TestCase {
        name: "NativeSwitcher"
        when: windowShown
        property var switcher: null

        function init() {
            failOnWarning(/.?/);
            TestFileStore.reset();
            testTheme.applyOptions(testTheme.normalized({animationsEnabled: false, textScale: 1.3}));
            output.width = 320;
            output.height = 240;
            root.activated = [];
            testMonitor.snapshot = {sessionEpoch:1};
            testMonitor.windows = Array.from({length: 10}, (_, i) => ({
                id: "window-" + i, title: "작업 문서 " + i + " — 긴 창 제목", appId: "app",
                active: i === 0, output: "test"
            }));
            switcher = createTemporaryObject(component, root);
            verify(switcher !== null);
        }
        function cleanup() {
            if (switcher) switcher.destroy();
            switcher = null;
            wait(0);
        }
        function part(name) {
            const item = findChild(switcher, name);
            verify(item !== null, name);
            return item;
        }
        function inView(index) {
            const strip = part("nativeSwitcherStrip");
            const card = strip.itemAtIndex(index);
            if (!card) return false;
            const point = card.mapToItem(strip, 0, 0);
            return point.x >= -1 && point.x + card.width <= strip.width + 1
                && point.y >= -1 && point.y + card.height <= strip.height + 1;
        }
        function show() {
            compare(switcher.open(false, true), "opened");
            tryVerify(() => inView(switcher.currentIndex));
            wait(0);
        }
        function assertBounds() {
            const panel = part("nativeSwitcherPanel");
            const strip = part("nativeSwitcherStrip");
            verify(panel.x >= 0 && panel.x + panel.width <= output.width);
            verify(panel.y >= 0 && panel.y + panel.height <= output.height);
            verify(strip.x >= 0 && strip.x + strip.width <= panel.width);
            verify(strip.y >= 0 && strip.y + strip.height <= panel.height);
            const card = strip.itemAtIndex(switcher.currentIndex);
            verify(card !== null);
            verify(card.width >= 48 && card.height >= 48);
        }
        function test_lazy_panel_preserves_mru_and_reuses_the_view() {
            const loader = part("nativeSwitcherPanelLoader");
            compare(loader.item, null);
            verify(findChild(switcher, "nativeSwitcherPanel") === null);
            // A window activation before the first Alt+Tab must still be
            // reflected in the most-recently-used ordering.
            testMonitor.windows = testMonitor.windows.map((row, index) =>
                Object.assign({}, row, {active: index === 5}));
            compare(switcher.recent[0], "window-5");
            compare(loader.item, null);
            show();
            compare(switcher.rows[0].id, "window-5");
            compare(switcher.rows[1].id, "window-0");
            compare(switcher.currentIndex, 1);
            const panel = loader.item;
            const strip = part("nativeSwitcherStrip");
            verify(panel !== null);
            tryVerify(() => panel.activeFocus);
            compare(switcher.cancel(), "cancelled");
            compare(loader.item, panel);
            show();
            compare(loader.item, panel);
            compare(part("nativeSwitcherStrip"), strip);
            tryVerify(() => inView(switcher.currentIndex));
        }

        function test_same_turn_cancel_retains_the_first_panel() {
            const loader = part("nativeSwitcherPanelLoader");
            compare(loader.item, null);
            compare(switcher.open(false, true), "opened");
            const panel = loader.item;
            verify(panel !== null);
            compare(switcher.cancel(), "cancelled");
            compare(loader.item, panel);
            compare(switcher.open(false, true), "opened");
            compare(loader.item, panel);
            tryVerify(() => inView(switcher.currentIndex));
        }

        function test_narrow_screen_shows_neighbors_and_keeps_selection_on_rotation() {
            show();
            const strip = part("nativeSwitcherStrip");
            compare(strip.orientation, ListView.Vertical);
            verify(inView(0) && inView(1));
            const row = strip.itemAtIndex(1);
            const title = findChild(row, "nativeSwitcherCardTitle");
            const context = findChild(row, "nativeSwitcherCardContext");
            verify(!!title && !!context);
            verify(title.width >= 160 && title.y + title.height <= context.y);
            verify(context.visible && context.y + context.height <= row.height);
            verify(part("nativeSwitcherPositionRail").visible);
            assertBounds();
            keyClick(Qt.Key_Down);
            tryVerify(() => switcher.currentRow.id === "window-2" && inView(2));
            keyClick(Qt.Key_Up);
            tryVerify(() => switcher.currentRow.id === "window-1" && inView(1));
            keyClick(Qt.Key_End);
            tryVerify(() => inView(9));
            output.width = 800;
            tryCompare(strip, "orientation", ListView.Horizontal);
            tryVerify(() => inView(9));
            output.width = 240;
            output.height = 320;
            tryVerify(() => inView(7) && inView(8) && inView(9));
            assertBounds();
            keyClick(Qt.Key_Return);
            tryCompare(root, "activated", ["window-9"]);
        }

        function test_page_keys_skip_whole_visible_groups_and_stop_at_ends() {
            output.width = 800;
            output.height = 480;
            show();
            const strip = part("nativeSwitcherStrip");
            const card = strip.itemAtIndex(1);
            verify(!!card);
            const page = Math.floor((strip.width + strip.spacing) / (card.width + strip.spacing));
            verify(page > 1);
            keyClick(Qt.Key_PageDown);
            compare(switcher.currentRow.id, "window-" + (1 + page));
            tryVerify(() => inView(1 + page));
            keyClick(Qt.Key_PageUp);
            compare(switcher.currentRow.id, "window-1");
            keyClick(Qt.Key_PageUp);
            compare(switcher.currentRow.id, "window-0");
            keyClick(Qt.Key_End);
            keyClick(Qt.Key_PageDown);
            compare(switcher.currentRow.id, "window-9");
            tryVerify(() => inView(9));
        }

        function test_selected_title_and_app_identity_survive_long_context() {
            const title = "기획 자료 — 같은 제목의 아주 긴 작업 문서 최종본.odt";
            testMonitor.windows = ["firefox", "org.kde.kate"].map((id, i) => ({
                id: String(i), appId: id, title: title, active: !i, workspace: 12, output: "HDMI-A-1"
            }));
            show();
            const strip = part("nativeSwitcherStrip");
            const selected = strip.itemAtIndex(1);
            verify(selected.Accessible.name.includes("Kate"));
            verify(selected.Accessible.name.includes(title));
            verify(selected.Accessible.name.includes("작업 공간 12 · HDMI-A-1"));
            const info = findChild(selected, "nativeSwitcherCardContext");
            verify(!!info);
            verify(info.visible && info.text.startsWith("Kate"));
            const heading = part("nativeSwitcherSelectedTitle");
            const counter = part("nativeSwitcherHeader");
            compare(heading.text, title);
            compare(heading.elide, Text.ElideMiddle);
            verify(heading.width > counter.width && heading.x + heading.width <= counter.x);
            verify(heading.visible && !counter.truncated);
            keyClick(Qt.Key_Home);
            tryVerify(() => inView(0));
            verify(strip.itemAtIndex(0).Accessible.name.includes("Firefox"));
        }

        function test_app_name_is_only_suppressed_as_a_separate_title_suffix() {
            testMonitor.windows = ["Skate", "Notes — Kate", "KATE"].map((title, i) => ({
                id: String(i), appId: "org.kde.kate", title, active: i === 0, output: "DP-1"
            }));
            show();
            const strip = part("nativeSwitcherStrip");
            for (let i = 0; i < 3; ++i) {
                switcher.select(i);
                tryVerify(() => inView(i));
                const row = strip.itemAtIndex(i);
                const info = findChild(row, "nativeSwitcherCardContext");
                verify(!!info);
                compare(info.text.startsWith("Kate · "), i === 0);
                verify(info.text.endsWith("DP-1"));
                compare(row.Accessible.name.includes(", Kate · DP-1"), i === 0);
            }
        }

        function test_closed_switcher_releases_delegates_and_keeps_the_strip() {
            show();
            const strip = part("nativeSwitcherStrip");
            compare(strip.count, 10);
            switcher.cancel();
            compare(strip.count, 0);
            compare(part("nativeSwitcherStrip"), strip);
            show();
            compare(strip.count, 10);
            verify(inView(1));
        }

        function test_geometry_rotation_and_keyboard_commit() {
            show();
            compare(switcher.currentIndex, 1);
            verify(part("nativeSwitcherHeader").text.startsWith("2/10"));
            assertBounds();
            const surface = part("nativeSwitcher");
            tryVerify(() => surface.activeFocus);
            keyClick(Qt.Key_End);
            tryCompare(switcher, "currentIndex", 9);
            tryVerify(() => inView(9));
            output.width = 240;
            output.height = 320;
            tryVerify(() => inView(9));
            assertBounds();
            compare(switcher.currentIndex, 9);
            keyClick(Qt.Key_Return);
            tryCompare(switcher, "shown", false);
            compare(root.activated, ["window-9"]);
        }
        function test_semantic_select_commits_current_window() {
            show();
            const surface = part("nativeSwitcher");
            tryVerify(() => surface.activeFocus);
            keyClick(Qt.Key_End);
            tryCompare(switcher, "currentIndex", 9);
            keyClick(Qt.Key_Select);
            tryCompare(switcher, "shown", false);
            compare(root.activated, ["window-9"]);
        }
        function test_reopen_reveals_unchanged_selection_and_card_click() {
            show();
            const strip = part("nativeSwitcherStrip");
            strip.positionViewAtIndex(9, ListView.End);
            tryVerify(() => !inView(1));
            compare(switcher.currentIndex, 1);
            compare(switcher.cancel(), "cancelled");
            show();
            compare(switcher.currentIndex, 1);
            tryVerify(() => inView(1));
            const card = strip.itemAtIndex(1);
            mouseClick(card, card.width / 2, card.height / 2);
            tryCompare(switcher, "shown", false);
            compare(root.activated, ["window-1"]);
        }
        function test_current_window_marker_survives_compact_and_large_text() {
            show();
            switcher.select(0);
            tryVerify(() => inView(0));
            const strip = part("nativeSwitcherStrip");
            let card = strip.itemAtIndex(0);
            let title = findChild(card, "nativeSwitcherCardTitle");
            let badge = findChild(card, "nativeSwitcherActive");
            verify(title !== null && badge !== null);
            verify(title.text.startsWith("지금 · "));
            compare(badge.visible, false);

            output.width = 1024;
            output.height = 720;
            testTheme.applyOptions(testTheme.normalized({animationsEnabled: false, textScale: 1}));
            tryVerify(() => inView(0));
            tryVerify(() => {
                const current = strip.itemAtIndex(0);
                return current && findChild(current, "nativeSwitcherActive").visible;
            });
            card = strip.itemAtIndex(0);
            title = findChild(card, "nativeSwitcherCardTitle");
            badge = findChild(card, "nativeSwitcherActive");
            const content = findChild(card, "nativeSwitcherCardContent");
            compare(title.text, testMonitor.windows[0].title);
            verify(badge.y + badge.height <= content.y, "badge does not cover the icon or title");
        }
        function test_window_context_disambiguates_same_titles_and_yields_on_small_output() {
            testMonitor.snapshot = {sessionEpoch:1,workspaces:[
                {id:"hyprland:1",name:"모델링",index:1},{id:"hyprland:2",name:"렌더링",index:2}
            ]};
            testMonitor.windows = [
                {id:"a",title:"Blender",appId:"blender",output:"DP-1",workspaceRef:"hyprland:1",active:true},
                {id:"b",title:"Blender",appId:"blender",output:"HDMI-A-1",workspaceRef:"hyprland:2",minimized:true,active:false}
            ];
            output.width = 1024;
            output.height = 720;
            testTheme.applyOptions(testTheme.normalized({animationsEnabled:false,textScale:1}));
            show();
            const strip = part("nativeSwitcherStrip");
            const selected = strip.itemAtIndex(1);
            verify(!!selected);
            const context = findChild(selected,"nativeSwitcherCardContext");
            const title = findChild(selected,"nativeSwitcherCardTitle");
            verify(!!context && context.visible);
            compare(title.text,"Blender");
            compare(context.text,"최소화 · 작업 공간 렌더링 · HDMI-A-1");
            verify(selected.Accessible.name.includes(context.text));
            verify(part("nativeSwitcherHeader").text.includes(context.text));
            const content = findChild(selected,"nativeSwitcherCardContent");
            verify(content.height <= selected.height);
            assertBounds();
            output.width = 180;
            output.height = 120;
            tryVerify(() => inView(1));
            const compact = strip.itemAtIndex(1);
            verify(!!compact);
            tryCompare(findChild(compact,"nativeSwitcherCardContext"),"visible",false);
            verify(compact.Accessible.name.includes("HDMI-A-1"));
            assertBounds();
            compare(switcher.currentRow.id,"b");
            keyClick(Qt.Key_Return);
            tryCompare(switcher,"shown",false);
            compare(root.activated,["b"]);
        }
        function test_window_schematic_preserves_snapshot_and_yields_to_icon() {
            output.width = 1024;
            output.height = 720;
            testTheme.applyOptions(testTheme.normalized({animationsEnabled: false, textScale: 1,
                graphicsQuality: "balanced", graphicsOnBattery: false}));
            testMonitor.windows = [
                {id:"wide", title:"Blender", appId:"blender", active:true,
                    geometry:{x:0,y:0,width:1920,height:1080}},
                {id:"tall", title:"Blender", appId:"blender", active:false,
                    geometry:{x:0,y:0,width:1080,height:1920}},
                {id:"unknown", title:"Blender", appId:"blender", active:false}
            ];
            show();
            const strip = part("nativeSwitcherStrip");
            const a = strip.itemAtIndex(0);
            const b = strip.itemAtIndex(1);
            const c = strip.itemAtIndex(2);
            verify(a && b && c);
            const wide = findChild(a, "nativeSwitcherCandyFrame");
            const tall = findChild(b, "nativeSwitcherCandyFrame");
            const fallback = findChild(c, "nativeSwitcherCandyFrame");
            const slot = findChild(b, "nativeSwitcherWindowSlot");
            const icon = findChild(b, "nativeSwitcherCandyIcon");
            const fallbackIcon = findChild(c, "nativeSwitcherCandyIcon");
            verify(wide.visible && tall.visible && !fallback.visible);
            fuzzyCompare(wide.width / wide.height, 1920 / 1080, 0.0001);
            fuzzyCompare(tall.width / tall.height, 1080 / 1920, 0.0001);
            verify(icon.x >= tall.x && icon.x + icon.width <= tall.x + tall.width);
            compare(fallbackIcon.width, slot.height);
            verify(b.Accessible.description.includes("1080 × 1920"));
            const before = Qt.size(b.width,b.height);
            switcher.select(0);
            compare(wide.border.width,2);
            compare(tall.border.width,1);
            compare(Qt.size(b.width,b.height),before);
            testTheme.graphicsQuality = "simple";
            tryCompare(slot,"shaded",false);
            verify(tall.visible);
            testMonitor.windows = testMonitor.windows.map(row => row.id === "tall"
                ? Object.assign({},row,{geometry:{x:0,y:0,width:800,height:800}}) : row);
            fuzzyCompare(tall.width / tall.height,1080 / 1920,0.0001);
            switcher.cancel();
            tryCompare(switcher,"shown",false);
            show();
            const current = strip.itemAtIndex(1);
            const fresh = findChild(current,"nativeSwitcherCandyFrame");
            fuzzyCompare(fresh.width / fresh.height,1,0.0001);
            output.width = 180;
            output.height = 120;
            tryVerify(() => inView(switcher.currentIndex));
            const compact = strip.itemAtIndex(switcher.currentIndex);
            tryCompare(findChild(compact,"nativeSwitcherCandyFrame"),"visible",false);
            assertBounds();
            compare(root.activated.length,0);
        }
        function test_selection_ring_and_position_follow_exact_target() {
            output.width = 800;
            output.height = 480;
            show();
            const strip = part("nativeSwitcherStrip");
            const rail = part("nativeSwitcherPositionRail");
            const marker = part("nativeSwitcherPositionMarker");
            verify(rail.visible);
            switcher.select(0);
            tryVerify(() => inView(0));
            const first = strip.itemAtIndex(0);
            const second = strip.itemAtIndex(1);
            verify(first && second);
            const firstRing = findChild(first, "nativeSwitcherSelectionRing");
            const secondRing = findChild(second, "nativeSwitcherSelectionRing");
            verify(firstRing.visible);
            verify(!secondRing.visible);
            compare(marker.x, 0);
            switcher.select(1);
            compare(firstRing.visible, false);
            compare(secondRing.visible, true);
            verify(marker.x > 0);
            compare(secondRing.x, 2);
            compare(secondRing.width, second.width - 4);
            compare(secondRing.enabled, false);
            compare(first.Accessible.selected, false);
            compare(second.Accessible.selected, true);
            switcher.select(9);
            tryVerify(() => inView(9));
            fuzzyCompare(marker.x + marker.width, rail.width, 0.01);
            testMonitor.windows = testMonitor.windows.filter(row => row.id !== "window-9");
            tryCompare(switcher, "currentIndex", -1);
            compare(rail.visible, false);
            compare(switcher.commit(), "empty");
            compare(root.activated.length, 0);
        }
        function test_elastic_selection_stays_inside_slot_and_reduced_motion_snaps() {
            output.width = 800;
            output.height = 480;
            testTheme.applyOptions(testTheme.normalized({animationsEnabled: true, textScale: 1}));
            show();
            const strip = part("nativeSwitcherStrip");
            switcher.select(0);
            tryVerify(() => inView(0));
            const a = strip.itemAtIndex(0);
            const b = strip.itemAtIndex(1);
            verify(a && b);
            const bounds = Qt.size(a.width, a.height);
            switcher.select(1);
            for (let frame = 0; frame < 8; ++frame) {
                verify(a.paintScale >= 0.96 && a.paintScale <= 1);
                verify(b.paintScale >= 0.96 && b.paintScale <= 1);
                compare(Qt.size(a.width, a.height), bounds);
                compare(findChild(a, "nativeSwitcherSelectionRing").visible, false);
                compare(findChild(b, "nativeSwitcherSelectionRing").visible, true);
                wait(16);
            }
            testTheme.applyOptions(testTheme.normalized({animationsEnabled: true, reducedMotion: true}));
            compare(a.paintScale, 1);
            compare(b.paintScale, 1);
            compare(switcher.currentIndex, 1);
            compare(switcher.commit(), "activated");
            compare(root.activated, ["window-1"]);
        }

        function test_reused_id_loses_recency_and_cannot_commit_old_card() {
            show();
            const oldCard = switcher.currentRow;
            testMonitor.windows = testMonitor.windows.map(row => row.id === oldCard.id
                ? Object.assign({}, row, {appId:"replacement"}) : row);
            tryCompare(switcher, "currentIndex", -1);
            verify(!switcher.selectRow(oldCard));
            compare(switcher.commit(), "empty");
            compare(root.activated.length, 0);
            testMonitor.windows = testMonitor.windows.map(row =>
                Object.assign({}, row, {active: row.id === "window-3"}));
            compare(switcher.recent[0], "window-3");
            testMonitor.windows = testMonitor.windows.map(row => row.id === "window-3"
                ? Object.assign({}, row, {appId:"another",active:false}) : row);
            verify(!switcher.recent.includes("window-3"));
            show();
            verify(switcher.rows.some(row => row.id === "window-3" && row.appId === "another"));
        }
        function test_ambiguous_id_never_dispatches_activation() {
            show();
            const selected = switcher.currentRow;
            testMonitor.windows = testMonitor.windows.concat([{id:selected.id,appId:"other"}]);
            tryCompare(switcher, "currentIndex", -1);
            verify(!switcher.selectRow(selected));
            compare(switcher.commit(), "empty");
            compare(root.activated.length, 0);
            show();
            verify(!switcher.rows.some(row => row.id === selected.id));
        }
        function test_held_tap_does_not_commit_after_membership_changes() {
            show();
            const strip = part("nativeSwitcherStrip");
            const card = strip.itemAtIndex(1);
            verify(!!card);
            const point = card.mapToItem(strip, card.width / 2, card.height / 2);
            mousePress(strip, point.x, point.y);
            tryVerify(() => card.pressIntent !== null);
            // The target survives, but a preceding card disappears and the
            // strip may reposition. No action may come from the old press.
            testMonitor.windows = testMonitor.windows.filter(row => row.id !== "window-0");
            tryCompare(switcher, "currentIndex", 0);
            mouseRelease(strip, point.x, point.y);
            wait(0);
            compare(root.activated.length, 0);
            if (!switcher.shown) show();
            tryVerify(() => inView(switcher.currentIndex));
            const live = strip.itemAtIndex(switcher.currentIndex);
            const expected = switcher.currentRow.id;
            mouseClick(live, live.width / 2, live.height / 2);
            tryCompare(switcher, "shown", false);
            compare(root.activated, [expected]);
        }
        function test_removed_selection_never_activates_another_window() {
            show();
            testMonitor.windows = testMonitor.windows.filter(row => row.id !== "window-1");
            tryCompare(switcher, "currentIndex", -1);
            compare(switcher.commit(), "empty");
            compare(root.activated.length, 0);
        }
    }
}
