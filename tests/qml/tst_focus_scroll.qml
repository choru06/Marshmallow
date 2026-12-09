// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 360
    height: 400
    property string panel: "widgets"
    Shell.Config { id: config }
    Shell.TimerState { id: countdown; theme: config }
    QtObject { id: clock; property date date: new Date(2026, 11, 2, 18, 30) }
    QtObject {
        id: scene
        property var theme: config
        property var shellTimer: countdown
        property var clock: clock
        property color panelColor: config.paper
        property string mood: "calm"
        property bool quiet: false
        property int noteCount: 0
        property string greeting: "좋은 저녁이에요"
        property bool calendarOpen: false
        function openPage(page) {}
    }
    QtObject {
        id: media
        readonly property var player: media
        readonly property string trackKey: "focus-scroll-track"
        property bool present: true
        property bool playing: true
        property string title: "오후의 음악"
        property string artist: "마시멜로"
        property bool canPrevious: true
        property bool canToggle: true
        property bool canNext: true
        function toggle() { playing = !playing; }
        function previous() {}
        function next() {}
    }
    Shell.ToolPage {
        id: toolScroll
        width: 300
        height: 240
        visible: root.panel === "tool"
        Item {
            width: 280
            implicitHeight: 700
            Item {
                id: toolAncestor
                width: 280; height: 80
                y: 20
                Button { id: toolTarget; width: 120; height: 48; text: "Tool target" }
            }
        }
    }
    Shell.FocusScrollView {
        id: widgetsScroll
        width: 300
        height: 240
        visible: root.panel === "widgets"
        Shell.WidgetBoard {
            id: board
            width: widgetsScroll.availableWidth
            shell: scene
            media: media
        }
    }
    Shell.FocusScrollView {
        id: appearanceScroll
        width: 300
        height: 240
        visible: root.panel === "appearance"
        Shell.AppearanceSettings {
            id: appearance
            width: appearanceScroll.availableWidth
            theme: config
            selectedSection: "profiles"
            onSelectedSectionChanged: appearanceScroll.scrollToTop()
        }
    }
    Shell.FocusScrollView {
        id: tallScroll
        width: 300
        height: 240
        visible: root.panel === "tall"
        Column {
            width: tallScroll.availableWidth
            Item { width: 1; height: 150 }
            TextArea { id: tallEditor; width: parent.width; height: 480; text: "큰 입력 영역" }
            Item { width: 1; height: 100 }
        }
    }

    Shell.FocusScrollView {
        id: shortEditorScroll
        width: 300; height: 240
        visible: root.panel === "shortEditor"
        Column {
            width: shortEditorScroll.availableWidth
            Item { width: 1; height: 150 }
            TextArea { id: shortEditor; width: parent.width; height: 120; text: "첫 줄\n둘째 줄\n셋째 줄\n넷째 줄" }
            Item { width: 1; height: 400 }
        }
    }
    Shell.FocusScrollView {
        id: transformedScroll
        width: 300
        height: 240
        visible: root.panel === "transformed"
        Item {
            width: transformedScroll.availableWidth
            implicitHeight: 620
            height: implicitHeight
            Button {
                id: transformedAlternate
                x: 10; y: 8
                width: 100; height: 40
                text: "다른 버튼"
            }
            Item {
                id: transformedParent
                width: parent.width
                height: 300
                transformOrigin: Item.TopLeft
                Button {
                    id: transformedButton
                    x: 10; y: 190
                    width: 100; height: 40
                    transformOrigin: Item.TopLeft
                    scale: 2
                    text: "확대된 버튼"
                }
            }
        }
    }

    Shell.FocusScrollView {
        id: clippedScroll
        width: 300
        height: 240
        visible: root.panel === "clipped"
        Item {
            width: clippedScroll.availableWidth
            implicitHeight: 700
            height: implicitHeight
            Item {
                id: clippingParent
                x: 20; y: 400
                width: 100; height: 100
                clip: true
                Button {
                    id: clippedButton
                    x: 120; y: 10
                    width: 60; height: 40
                    text: "숨은 포커스"
                }
            }
        }
    }
    Shell.FocusScrollView {
        id: heldScroll
        width: 300
        height: 380
        visible: root.panel === "held"
        Column {
            width: heldScroll.availableWidth
            spacing: 8
            Shell.TouchButton { id: heldButton; theme: config; width: 200; text: "누르기" }
            Shell.ListRow { id: heldRow; theme: config; width: parent.width; text: "행" }
            Shell.Segmented {
                id: heldSegments
                theme: config
                width: parent.width
                options: [["a", "하나"], ["b", "둘"]]
                current: "a"
            }
            Shell.LevelBar { id: heldLevel; theme: config; width: parent.width; label: "음량"; symbol: "speaker"; level: 40 }
            Shell.AdjustRow {
                id: heldAdjust
                theme: config
                width: parent.width
                title: "속도"; keyName: "held"
                value: 1; minimum: 0; maximum: 2; increment: 0.25
            }
            Item { id: heldFiller; width: 1; height: 600 }
        }
    }
    Component {
        id: disposableButton
        Shell.TouchButton { theme: config; width: 120; text: "임시" }
    }
    SignalSpy { id: heldClicks; target: heldButton; signalName: "clicked" }

    TestCase {
        name: "KeyboardFocusScrolling"
        when: windowShown
        function init() {
            root.panel = "widgets";
            countdown.cancel();
            media.playing = true;
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({animationsEnabled: false, widgetEnabled: ["clock", "timer", "memo", "media"]}));
            widgetsScroll.height = 240;
            appearanceScroll.height = 240;
            appearance.selectedSection = "profiles";
            widgetsScroll.scrollToTop();
            appearanceScroll.scrollToTop();
            tallEditor.text = "큰 입력 영역";
            tallScroll.scrollToTop();
            transformedScroll.height = 240;
            transformedParent.y = 0;
            transformedParent.clip = false;
            transformedButton.x = 10;
            transformedParent.scale = 1;
            transformedButton.scale = 2;
            transformedButton.rotation = 0;
            transformedScroll.scrollToTop();
            wait(30);
        }
        function visibleIn(item, viewport) {
            const point = item.mapToItem(viewport, 0, 0);
            return point.y >= -1 && point.y + item.height <= viewport.height + 1;
        }
        function tabTo(item) {
            for (let step = 0; step < 60 && !item.activeFocus; step++) {
                keyClick(Qt.Key_Tab);
                wait(0);
            }
            verify(item.activeFocus, "Tab reaches the intended control");
        }
        function openHeld(options) {
            config.applyOptions(config.normalized(Object.assign({animationsEnabled: false}, options || {})));
            root.panel = "held";
            heldButton.enabled = true;
            heldButton.visible = true;
            heldAdjust.visible = true;
            heldFiller.visible = true;
            heldScroll.scrollToTop();
            wait(30);
            heldClicks.clear();
        }
        function test_tool_page_ignores_focus_outside_horizontal_viewport() {
            root.panel = "tool";
            toolAncestor.y = 520;
            toolTarget.x = toolScroll.width + 20;
            toolScroll.scroller.contentY = 0;
            try {
                toolTarget.forceActiveFocus(Qt.TabFocusReason);
                tryCompare(toolTarget,"activeFocus",true);
                wait(80);
                compare(toolScroll.scroller.contentY,toolScroll.scroller.originY);
                toolTarget.x=10;
                tryVerify(() => visibleIn(toolTarget,toolScroll.scroller));
            } finally { toolTarget.x=0; toolAncestor.y=20; }
        }
        function test_tool_page_reveals_focus_when_ancestor_moves() {
            root.panel = "tool";
            toolAncestor.y = 20;
            toolScroll.scroller.contentY = 0;
            toolTarget.forceActiveFocus(Qt.TabFocusReason);
            tryCompare(toolTarget, "activeFocus", true);
            toolAncestor.y = 520;
            tryVerify(() => toolScroll.scroller.contentY > 250);
            verify(visibleIn(toolTarget, toolScroll.scroller));
            toolScroll.followFocus = false;
            toolScroll.scroller.contentY = 0;
            toolAncestor.y = 580;
            wait(30);
            compare(toolScroll.scroller.contentY, 0);
        }
        function test_horizontally_clipped_focus_does_not_pull_viewport() {
            root.panel = "transformed";
            transformedParent.clip = true;
            transformedButton.x = transformedParent.width + 10;
            transformedAlternate.forceActiveFocus(Qt.TabFocusReason);
            transformedScroll.scrollToTop();
            transformedButton.forceActiveFocus(Qt.TabFocusReason);
            wait(80);
            compare(transformedScroll.flickable.contentY, transformedScroll.flickable.originY);
            transformedButton.x = 10;
            tryVerify(() => transformedScroll.flickable.contentY > transformedScroll.flickable.originY);
        }
        function test_horizontally_clipped_focus_does_not_move_viewport() {
            root.panel="clipped";
            clippedButton.x=120;
            clippedScroll.scrollToTop();
            clippedButton.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(()=>clippedButton.activeFocus);
            wait(40);
            compare(clippedScroll.flickable.contentY,clippedScroll.flickable.originY);
            clippedButton.x=10;
            tryVerify(()=>clippedScroll.flickable.contentY>clippedScroll.flickable.originY);
            verify(visibleIn(clippedButton,clippedScroll.flickable));
        }
        function test_scroll_lock_counts_holders_and_never_goes_negative() {
            openHeld();
            compare(heldScroll.flickable.interactive, true);
            heldScroll.releaseScrollLock(0);
            compare(heldScroll.interactionLocks, 0);
            // A slider's hold is immediate and lasts until every holder lets go.
            const a = heldScroll.acquireScrollLock(true);
            const b = heldScroll.acquireScrollLock();
            compare(heldScroll.flickable.interactive, false);
            heldScroll.releaseScrollLock(a);
            heldScroll.releaseScrollLock(a);
            compare(heldScroll.flickable.interactive, false);
            heldScroll.releaseScrollLock(b);
            compare(heldScroll.flickable.interactive, true);
            // Any other control takes the hold only after resting for a moment.
            const delayed = heldScroll.acquireScrollLock();
            compare(heldScroll.interactionLocks, 1);
            compare(heldScroll.flickable.interactive, true, "a fresh press can still become a scroll");
            tryCompare(heldScroll.flickable, "interactive", false, 1000);
            heldScroll.releaseScrollLock(delayed);
            compare(heldScroll.flickable.interactive, true);
            // A press released early never locks.
            const brief = heldScroll.acquireScrollLock();
            heldScroll.releaseScrollLock(brief);
            wait(220);
            compare(heldScroll.flickable.interactive, true);
        }
        function test_presentation_reset_rejects_old_release() {
            openHeld();
            const old = heldScroll.acquireScrollLock(true);
            heldScroll.scrollToTop();
            verify(heldScroll.topPending);
            root.panel = "widgets";
            tryCompare(heldScroll, "interactionLocks", 0);
            verify(!heldScroll.topPending);
            root.panel = "held";
            tryVerify(() => heldScroll.presentationActive);
            const fresh = heldScroll.acquireScrollLock(true);
            verify(fresh !== old);
            heldScroll.releaseScrollLock(old);
            compare(heldScroll.interactionLocks, 1);
            verify(!heldScroll.flickable.interactive);
            heldScroll.releaseScrollLock(fresh);
            verify(heldScroll.flickable.interactive);
        }
        function test_a_drag_that_starts_at_once_on_a_button_or_row_scrolls_the_view_data() {
            return [{tag: "button"}, {tag: "row"}, {tag: "segment"}];
        }
        function test_a_drag_that_starts_at_once_on_a_button_or_row_scrolls_the_view(data) {
            openHeld();
            const item = {button: heldButton, row: heldRow, segment: heldSegments}[data.tag];
            const x = item.width / 4, y = item.height / 2;
            const start = item.mapToItem(root, x, y);
            const finger = touchEvent(root);
            finger.press(0, root, start.x, start.y).commit();
            compare(heldScroll.flickable.interactive, true, "not locked from the first contact");
            // The topmost control sits near the window's edge: stay inside it.
            const travel = Math.min(120, start.y - 2);
            for (let step = 1; step <= 8; ++step) {
                finger.move(0, root, start.x, start.y - step * travel / 8).commit();
                wait(10);
            }
            verify(heldScroll.flickable.contentY > heldScroll.flickable.originY, "the page scrolled");
            verify(!heldScroll.followFocus, "manual dragging owns the viewport");
            wait(220);
            compare(heldScroll.flickable.interactive, true, "a scroll in progress is never locked");
            finger.release(0, root, start.x, start.y - travel).commit();
            tryCompare(heldScroll, "interactionLocks", 0);
            compare(heldClicks.count, 0, "a scroll is not a click");
            heldScroll.scrollToTop();
        }
        function test_held_controls_keep_the_view_still_under_a_dragging_finger_data() {
            return [{tag: "button"}, {tag: "row"}, {tag: "segment"}, {tag: "level"}, {tag: "slider"}];
        }
        function test_held_controls_keep_the_view_still_under_a_dragging_finger(data) {
            openHeld();
            const item = {button: heldButton, row: heldRow, segment: heldSegments,
                          level: heldLevel, slider: findChild(heldAdjust, "heldSlider")}[data.tag];
            const x = item.width / 4, y = item.height / 2;
            const start = item.mapToItem(root, x, y);
            const finger = touchEvent(root);
            finger.press(0, root, start.x, start.y).commit();
            wait(20);
            compare(heldScroll.interactionLocks, 1);
            // Sliders hold at once; the other controls after the finger has rested.
            if (data.tag === "level" || data.tag === "slider") compare(heldScroll.flickable.interactive, false);
            else tryCompare(heldScroll.flickable, "interactive", false, 1000);
            for (let step = 1; step <= 6; ++step) {
                finger.move(0, root, start.x, start.y - step * 20).commit();
                wait(20);
            }
            compare(heldScroll.interactionLocks, 1, "still held after sliding off the control");
            compare(heldScroll.flickable.contentY, heldScroll.flickable.originY);
            finger.release(0, root, start.x, start.y - 120).commit();
            tryCompare(heldScroll, "interactionLocks", 0);
            compare(heldScroll.flickable.interactive, true);
        }
        function test_hold_is_released_when_the_control_is_disabled_hidden_or_destroyed() {
            openHeld();
            for (const property of ["enabled", "visible"]) {
                mousePress(heldButton, 20, 20);
                compare(heldScroll.interactionLocks, 1);
                verify(heldButton.activeFocus, "focus stays on the held control");
                heldButton[property] = false;
                compare(heldScroll.interactionLocks, 0, property);
                mouseRelease(root, 20, 20);
                heldButton[property] = true;
                wait(20);
            }
            heldAdjust.visible = false;
            heldFiller.visible = false;
            const temporary = disposableButton.createObject(heldButton.parent);
            tryVerify(() => temporary.y > 0);
            wait(30);
            mousePress(temporary, 20, 20);
            compare(heldScroll.interactionLocks, 1);
            temporary.destroy();
            tryCompare(heldScroll, "interactionLocks", 0);
            mouseRelease(root, 20, 20);
        }
        function test_keyboard_activation_and_painted_pressed_state() {
            openHeld();
            heldButton.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            compare(heldScroll.interactionLocks, 1);
            compare(heldButton.visualFocus, true);
            keyRelease(Qt.Key_Space);
            compare(heldScroll.interactionLocks, 0);
            compare(heldClicks.count, 1);
        }
        function test_row_and_segment_content_follow_the_finger_and_rebound_data() {
            return [{tag: "row", reduced: false}, {tag: "segment", reduced: false},
                    {tag: "row-reduced", reduced: true}, {tag: "segment-reduced", reduced: true}];
        }
        function test_row_and_segment_content_follow_the_finger_and_rebound(data) {
            openHeld({animationsEnabled: true, motionDistance: 12, reducedMotion: data.reduced});
            const segment = data.tag.startsWith("segment");
            const item = segment ? heldSegments : heldRow;
            const pull = findChild(item, segment ? "segmentPointerPull" : "listRowPointerPull");
            verify(pull !== null);
            const x = item.width / 5, y = item.height / 2;
            mousePress(item, x, y);
            mouseMove(item, x + 40, y + 4, 20);
            compare(heldScroll.interactionLocks, 1);
            if (data.reduced) compare(pull.offset.x, 0);
            else {
                tryVerify(() => pull.offset.x > 0 && pull.offset.x <= 6);
                if (segment) fuzzyCompare(findChild(item, "segmentedIndicator").mapToItem(item, 0, 0).x, 4 + pull.offset.x, 0.01);
            }
            mouseRelease(item, x + 40, y + 4);
            compare(heldScroll.interactionLocks, 0);
            tryVerify(() => pull.offset.x === 0);
        }
        function test_tab_to_last_media_button_scrolls_widget_board() {
            findChild(board, "widgetSettings").forceActiveFocus(Qt.TabFocusReason);
            const toggle = findChild(board, "widgetMediaToggle");
            tabTo(toggle);
            tryVerify(() => visibleIn(toggle, widgetsScroll), 1000, "media action is visible in 300x240 viewport");
            verify(widgetsScroll.flickable.contentY > 0);
            keyClick(Qt.Key_Space);
            compare(media.playing, false);
        }
        function test_tab_to_profile_name_and_json_scrolls_settings() {
            root.panel = "appearance";
            wait(20);
            findChild(appearance, "preset_soft").forceActiveFocus(Qt.TabFocusReason);
            const name = findChild(appearance, "profileName");
            tabTo(name);
            tryVerify(() => visibleIn(name, appearanceScroll), 1000, "profile name is visible in 300x240 viewport");
            // Backup is a secondary level; open it before tabbing into the JSON editor.
            findChild(appearance, "presetSettings").backupOpen = true;
            const json = findChild(appearance, "customizationJson");
            tabTo(json);
            tryVerify(() => visibleIn(json, appearanceScroll), 1000, "JSON input is visible in 300x240 viewport");
            const writes = findChild(config, "settingsStore").writeCount;
            json.text = "{}";
            json.cursorPosition = json.length;
            keyClick(Qt.Key_Return, Qt.ControlModifier);
            compare(json.activeFocus, true, "scrolling never consumes the editor's key handling");
            compare(findChild(config, "settingsStore").writeCount, writes, "editor keys do not trigger an unrelated action");
        }
        function test_height_change_reveals_the_focused_widget_again() {
            const toggle = findChild(board, "widgetMediaToggle");
            toggle.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => visibleIn(toggle, widgetsScroll));
            widgetsScroll.height = 100;
            tryVerify(() => visibleIn(toggle, widgetsScroll), 1000, "rotation or resizing cannot strand the focused action");
            const flick = widgetsScroll.flickable;
            verify(flick.contentY >= flick.originY);
            verify(flick.contentY <= flick.originY + Math.max(0, flick.contentHeight - flick.height));
        }
        function test_tall_focus_target_aligns_top_and_reset_returns_to_start() {
            root.panel = "tall";
            wait(20);
            tallEditor.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => Math.abs(tallEditor.mapToItem(tallScroll, 0, 0).y - tallScroll.focusPadding) < 1);
            tallScroll.scrollToTop();
            compare(tallScroll.flickable.contentY, tallScroll.flickable.originY);
        }
        function test_tall_focus_preserves_visible_slice_during_layout_updates() {
            root.panel = "tall";
            wait(20);
            tallEditor.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => Math.abs(tallEditor.mapToItem(tallScroll, 0, 0).y - tallScroll.focusPadding) < 1);
            const flick = tallScroll.flickable;
            flick.contentY = 250;
            tallScroll.height = 200;
            wait(30);
            fuzzyCompare(flick.contentY, 250, 1);
            tallScroll.height = 240;
            tallScroll.scrollToTop();
        }
        function test_transformed_focus_reveals_painted_bounds() {
            root.panel = "transformed";
            wait(20);
            transformedButton.forceActiveFocus(Qt.TabFocusReason);
            function fullyVisible() {
                const button = transformedButton;
                const corners = [button.mapToItem(transformedScroll, 0, 0),
                                 button.mapToItem(transformedScroll, button.width, 0),
                                 button.mapToItem(transformedScroll, 0, button.height),
                                 button.mapToItem(transformedScroll, button.width, button.height)];
                const ys = corners.map(point => point.y);
                return Math.min(...ys) >= -1 && Math.max(...ys) <= transformedScroll.height + 1;
            }
            verify(transformedScroll.flickable.contentHeight > transformedScroll.flickable.height);
            tryVerify(fullyVisible);
            verify(transformedScroll.flickable.contentY > transformedScroll.flickable.originY);
            transformedButton.scale = 3;
            tryVerify(fullyVisible);
            transformedButton.scale = 1;
            transformedButton.rotation = 60;
            tryVerify(fullyVisible);
        }
        function test_ancestor_geometry_reveals_focus_without_moving_the_child() {
            root.panel = "transformed";
            transformedButton.scale = 1;
            wait(20);
            transformedButton.forceActiveFocus(Qt.TabFocusReason);
            function fullyVisible() {
                const top = transformedButton.mapToItem(transformedScroll, 0, 0).y;
                const bottom = transformedButton.mapToItem(transformedScroll, 0, transformedButton.height).y;
                return top >= -1 && bottom <= transformedScroll.height + 1;
            }
            tryVerify(fullyVisible);
            const originalY = transformedButton.y;
            const originalHeight = transformedScroll.flickable.contentHeight;
            transformedParent.y = 250;
            tryVerify(fullyVisible, 1000, "a moved ancestor must reveal its focused descendant");
            compare(transformedButton.y, originalY);
            compare(transformedScroll.flickable.contentHeight, originalHeight);
            transformedParent.y = 0;
            tryVerify(fullyVisible);
            transformedParent.scale = 2;
            tryVerify(fullyVisible, 1000, "an ancestor scale change also moves painted bounds");
            verify(transformedButton.activeFocus);
        }
        function test_manual_scroll_survives_ancestor_updates_until_new_focus() {
            root.panel = "transformed";
            transformedButton.scale = 1;
            wait(20);
            transformedButton.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => visibleIn(transformedButton, transformedScroll));
            const flick = transformedScroll.flickable;
            const before = flick.contentY;
            mouseWheel(transformedScroll, transformedScroll.width - 8, transformedScroll.height / 2, 0, -960, Qt.NoButton);
            tryVerify(() => flick.contentY > before + 100);
            tryCompare(flick, "moving", false);
            verify(!transformedScroll.followFocus);
            const position = flick.contentY;
            transformedParent.y = 20;
            transformedScroll.height = 220;
            wait(50);
            fuzzyCompare(flick.contentY, position, 1);
            verify(transformedButton.activeFocus);
            verify(!visibleIn(transformedButton, transformedScroll));
            // A new keyboard focus resumes ordinary focus visibility.
            transformedAlternate.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => visibleIn(transformedAlternate, transformedScroll));
            verify(transformedScroll.followFocus);
            transformedButton.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => visibleIn(transformedButton, transformedScroll));
            transformedParent.y = 250;
            tryVerify(() => visibleIn(transformedButton, transformedScroll));
        }
        function test_explicit_top_reset_waits_for_the_last_contact() {
            openHeld();
            const scroll = heldScroll.flickable;
            scroll.contentY = scroll.originY + 100;
            const before = scroll.contentY;
            verify(before > scroll.originY);
            const a = heldScroll.acquireScrollLock(true);
            const b = heldScroll.acquireScrollLock(true);
            heldScroll.scrollToTop();
            compare(heldScroll.topPending, true);
            compare(scroll.contentY, before);
            heldScroll.scheduleReveal();
            compare(heldScroll.revealPending, true);
            heldScroll.releaseScrollLock(a);
            compare(scroll.contentY, before);
            heldScroll.releaseScrollLock(b);
            compare(heldScroll.topPending, false);
            compare(heldScroll.revealPending, false);
            compare(scroll.contentY, scroll.originY);
            compare(scroll.interactive, true);
        }
        function test_manual_scroll_withdraws_a_pending_top_reset() {
            openHeld();
            const scroll = heldScroll.flickable;
            scroll.contentY = scroll.originY + 100;
            const before = scroll.contentY;
            const lease = heldScroll.acquireScrollLock(false);
            heldScroll.scrollToTop();
            heldScroll.suspendFocusFollowing();
            compare(heldScroll.topPending, false);
            heldScroll.releaseScrollLock(lease);
            wait(200);
            compare(scroll.contentY, before);
            compare(scroll.interactive, true);
        }
        function test_horizontally_unreachable_focus_does_not_move_page() {
            root.panel = "transformed";
            transformedButton.scale = 1;
            transformedButton.x = transformedScroll.width + 20;
            transformedParent.y = 250;
            transformedAlternate.forceActiveFocus(Qt.TabFocusReason);
            transformedScroll.scrollToTop();
            transformedButton.forceActiveFocus(Qt.TabFocusReason);
            wait(80);
            compare(transformedScroll.flickable.contentY, transformedScroll.flickable.originY);
            transformedButton.x = 10;
            tryVerify(() => visibleIn(transformedButton, transformedScroll));
        }
        function test_foreign_focus_cannot_restore_manual_scroll_following() {
            root.panel = "transformed";
            transformedButton.scale = 1;
            transformedButton.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => visibleIn(transformedButton, transformedScroll));
            transformedScroll.suspendFocusFollowing();
            const flick = transformedScroll.flickable;
            flick.contentY = 360;
            root.forceActiveFocus(Qt.OtherFocusReason);
            wait(30);
            verify(!transformedScroll.followFocus);
            fuzzyCompare(flick.contentY, 360, 1);
            transformedAlternate.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => visibleIn(transformedAlternate, transformedScroll));
            verify(transformedScroll.followFocus);
        }
        function test_editing_short_field_reveals_whole_outline() {
            root.panel="shortEditor";
            shortEditor.forceActiveFocus(Qt.TabFocusReason);
            shortEditor.cursorPosition=shortEditor.length;
            tryCompare(shortEditor,"activeFocus",true);
            shortEditorScroll.suspendFocusFollowing();
            const flick=shortEditorScroll.flickable;
            flick.contentY=190;
            verify(!visibleIn(shortEditor,flick));
            keyClick(Qt.Key_A);
            tryVerify(() => shortEditorScroll.followFocus);
            tryVerify(() => visibleIn(shortEditor,flick));
        }
        function test_keyboard_cursor_navigation_reveals_tall_editor_caret_without_editing() {
            tallEditor.text = Array(20).fill("입력 위치").join("\n");
            tallEditor.cursorPosition = 0;
            root.panel = "tall";
            wait(30);
            tallEditor.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => Math.abs(tallEditor.mapToItem(tallScroll, 0, 0).y - tallScroll.focusPadding) < 1);
            const original = tallEditor.text;
            const flick = tallScroll.flickable;
            const before = flick.contentY;
            keyClick(Qt.Key_End, Qt.ControlModifier);
            tryCompare(tallEditor, "cursorPosition", tallEditor.length);
            compare(tallEditor.text, original);
            tryVerify(() => {
                const rect = tallEditor.cursorRectangle;
                const caret = tallEditor.mapToItem(tallScroll, rect.x, rect.y);
                return caret.y >= -1 && caret.y + rect.height <= tallScroll.height + 1;
            });
            verify(flick.contentY > before);
            // A programmatic caret change must not reclaim a manual scroll.
            tallScroll.suspendFocusFollowing();
            flick.contentY = flick.originY;
            tallEditor.cursorPosition = 0;
            tallEditor.cursorPosition = tallEditor.length;
            wait(50);
            compare(flick.contentY, flick.originY);
            verify(!tallScroll.followFocus);
        }
        function test_editing_same_focused_editor_restores_caret_after_manual_scroll() {
            root.panel = "tall";
            wait(30);
            tallEditor.forceActiveFocus(Qt.TabFocusReason);
            tallEditor.cursorPosition = 0;
            tryVerify(() => tallScroll.flickable.contentY > 0);
            const flick = tallScroll.flickable;
            tallScroll.suspendFocusFollowing();
            flick.contentY = flick.originY + Math.max(0, flick.contentHeight - flick.height);
            verify(!tallScroll.followFocus);
            verify(tallEditor.activeFocus);
            keyClick(Qt.Key_A);
            tryVerify(() => tallScroll.followFocus);
            tryVerify(() => {
                const caret = tallEditor.mapToItem(tallScroll, tallEditor.cursorRectangle.x, tallEditor.cursorRectangle.y);
                return caret.y >= -1 && caret.y + tallEditor.cursorRectangle.height <= tallScroll.height + 1;
            });
        }
        function test_ancestor_changes_defer_reveal_while_held() {
            root.panel = "transformed";
            transformedButton.scale = 1;
            wait(20);
            transformedButton.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            const previous = transformedScroll.flickable.contentY;
            const lease = transformedScroll.acquireScrollLock(true);
            transformedParent.y = 250;
            tryCompare(transformedScroll, "revealPending", true);
            compare(transformedScroll.flickable.contentY, previous);
            transformedScroll.releaseScrollLock(lease);
            tryVerify(() => transformedButton.mapToItem(transformedScroll, 0, transformedButton.height).y
                <= transformedScroll.height + 1);
            verify(transformedButton.activeFocus);
        }
        function test_hidden_section_focus_does_not_override_scroll_to_top() {
            root.panel = "appearance";
            wait(20);
            const name = findChild(appearance, "profileName");
            name.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => visibleIn(name, appearanceScroll));
            verify(appearanceScroll.flickable.contentY > 0);
            appearance.selectedSection = "widgets";
            wait(30);
            compare(appearanceScroll.flickable.contentY, appearanceScroll.flickable.originY);
        }
    }
}
