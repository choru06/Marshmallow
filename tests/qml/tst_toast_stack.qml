// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 800
    height: 700
    property int defaultCalls: 0
    property int actionCalls: 0
    property int dismissCalls: 0
    property int popupCalls: 0
    property int nextNoteId: 1
    QtObject {
        id: popupTheme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property bool isDark: false
        property bool motionEnabled: true
        property bool reducedMotion: false
        property bool touchGesturesEnabled: true
        property bool fades: true
        property real motionStrength: 1
        property real travel: 12
        property string motionBase: "house"
        property string motionDessert: "marshmallow"
        property var motionOverrides: ({})
        property int radius: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? Math.min(ms, 80) : 0; }
    }
    QtObject {
        id: output
        property int width: 360
        property int height: 480
    }
    QtObject {
        id: center
        property var popups: []
        property var arrivalOrder: ({})
        function clean(text) { return text || ""; }
        function iconFor(note) { return ""; }
        function forgetPopup(note) {
            popups = popups.filter(item => item !== note);
        }
        function dismissPopup(note) {
            root.popupCalls++;
            forgetPopup(note);
        }
    }
    QtObject {
        id: scene
        property bool firstScreen: true
        // ScreenShell.toastOutput: undefined here means an older shell without it.
        property var toastOutput: undefined
        property var targetScreen: output
        property var theme: popupTheme
        property var notify: center
        // ScreenShell.islandRowBottom / islandBottom: 0 unless the island has its own row.
        property real islandRowBottom: 0
        property real islandBottom: 0
    }
    Component {
        id: noteComponent
        QtObject {
            property int id: 0
            Component.onCompleted: id = root.nextNoteId++
            property int urgency: 1
            property string appName: "알림 테스트"
            property string summary: "완료한 작업"
            property string body: "화면을 위아래로 움직여 모든 알림과 작업 버튼을 확인하세요."
            property string image: ""
            property int expireTimeout: 60
            property var actions: [
                {identifier: "default", text: "열기", invoke: () => root.defaultCalls++},
                {identifier: "reply", text: "답장", invoke: () => root.actionCalls++}
            ]
            signal closed()
            function dismiss() { root.dismissCalls++; closed(); }
        }
    }
    Component {
        id: stackComponent
        Shell.ToastStackFixture { shell: scene }
    }
    TestCase {
        name: "PopupStackBounds"
        when: windowShown
        property var stack: null
        function init() {
            failOnWarning(/.?/);
            output.width = 360;
            output.height = 480;
            scene.islandRowBottom = 0;
            scene.islandBottom = 0;
            popupTheme.motionEnabled = true;
            popupTheme.reducedMotion = false;
            popupTheme.touchGesturesEnabled = true;
            popupTheme.fades = true;
            root.defaultCalls = 0;
            root.actionCalls = 0;
            root.dismissCalls = 0;
            root.popupCalls = 0;
            center.popups = [];
            center.arrivalOrder = ({});
            scene.firstScreen = true;
            scene.toastOutput = undefined;
        }
        function cleanup() {
            if (stack) stack.destroy();
            stack = null;
            center.popups = [];
            wait(0);
        }
        function make(count, properties) {
            const notes = [];
            for (let i = 0; i < count; ++i) {
                const note = createTemporaryObject(noteComponent, root, properties || {});
                // Passing JS actions through createObject's QVariantMap copies
                // them on each read. Real notification actions have stable
                // object identity, which the press-time delivery guard requires.
                if (properties && properties.actions) note.actions = properties.actions;
                notes.push(note);
            }
            center.popups = notes;
            stack = createTemporaryObject(stackComponent, root);
            verify(stack !== null);
            waitForRendering(stack.contentItem);
            wait(100);
            return stack;
        }
        function part(name) {
            const item = findChild(stack, name);
            verify(item !== null, name + " exists");
            return item;
        }
        function card(index) { return part("notificationPopupCards").itemAt(index); }
        function assertInputBounds() {
            const region = stack.inputRegion;
            compare(region.x, stack.pad, "the left shadow stays click-through");
            compare(region.width, stack.width - 2 * stack.pad, "the right shadow stays click-through");
            verify(region.y >= 0 && region.y + region.height <= stack.height);
        }
        function swipeUp(viewport) {
            const x = viewport.width / 2;
            const startY = viewport.height - 28;
            const endY = 36;
            const finger = touchEvent(viewport);
            finger.press(0, viewport, x, startY).commit();
            try {
                for (let step = 1; step <= 4; ++step) {
                    finger.move(0, viewport, x, startY + (endY - startY) * step / 4).commit();
                    wait(25);
                }
            } finally {
                finger.release(0, viewport, x, endY).commit();
            }
            wait(100);
            viewport.cancelFlick();
        }
        // Popups appear on the output in use, not always on the first one.
        function test_popups_follow_the_active_output() {
            make(2);
            compare(stack.hostsPopups, true, "without an active output the first screen hosts them");
            compare(part("notificationPopupCards").count, 2);
            scene.toastOutput = false;
            compare(stack.visible, false, "another output is in use");
            compare(part("notificationPopupCards").count, 0);
            compare(root.popupCalls, 0, "moving away dismisses nothing");
            compare(root.dismissCalls, 0);
            scene.toastOutput = true;
            scene.firstScreen = false;
            tryCompare(stack, "visible", true);
            compare(part("notificationPopupCards").count, 2, "the active output shows them even when it is not first");
            scene.toastOutput = undefined;
            compare(stack.visible, false, "an older shell keeps the first-screen rule");
        }
        function test_narrow_outputs_include_the_shadow_in_window_bounds_data() {
            return [{tag: "280px", width: 280}, {tag: "320px", width: 320}, {tag: "360px", width: 360}];
        }
        function test_narrow_outputs_include_the_shadow_in_window_bounds(data) {
            output.width = data.width;
            make(1);
            verify(stack.x >= 0, "the native window starts inside the output");
            verify(stack.x + stack.width <= output.width, "the native window including shadow fits");
            assertInputBounds();
            const toast = card(0);
            for (const name of ["notificationClose", "notificationAction"]) {
                const button = findChild(toast, name);
                const position = button.mapToItem(stack.contentItem, 0, 0);
                verify(button.width >= 48 && button.height >= 48);
                verify(position.x >= 0 && position.x + button.width <= stack.width);
            }
        }
        function test_shadow_budget_yields_on_short_outputs() {
            output.width = 280;
            output.height = 120;
            make(1, {urgency: 2});
            verify(stack.pad < 22);
            verify(stack.x >= 0 && stack.x + stack.width <= output.width);
            verify(stack.y >= 0 && stack.y + stack.height <= output.height);
            assertInputBounds();
            output.width = 360;
            output.height = 480;
            tryCompare(stack, "pad", 22);
            tryVerify(() => stack.inputRegion.width === stack.width - 2 * stack.pad);
            assertInputBounds();
            compare(root.popupCalls, 0);
        }
        function test_collapsed_output_keeps_window_inside_and_recovers() {
            make(1, {urgency:2});
            for(const size of [48,32,16,1]) {
                output.width=size;
                output.height=size;
                tryCompare(stack,"width",size);
                tryCompare(stack,"height",size);
                // Qt's offscreen platform keeps a 2px frame margin around top-level
                // windows, so the native x/y cannot reach 0 here. Judge the placement
                // the production layer-shell margins request instead.
                const left = output.width - stack.width - stack.testRightMargin;
                verify(stack.testRightMargin >= 0 && left >= 0, "horizontal placement fits " + size);
                verify(stack.testTopMargin >= 0 && stack.testTopMargin + stack.height <= output.height,
                       "vertical placement fits " + size);
                tryVerify(() => stack.inputRegion.width === stack.width - 2 * stack.pad
                                && stack.inputRegion.y + stack.inputRegion.height <= stack.height);
                assertInputBounds();
            }
            output.width=360;
            output.height=480;
            tryCompare(stack,"pad",22);
            tryCompare(stack,"horizontalEdge",2);
            assertInputBounds();
            compare(root.popupCalls,0);
        }
        function test_popups_start_below_the_islands_own_row() {
            output.width = 800;
            output.height = 1280;
            make(1);
            const plainTop = stack.y + card(0).mapToItem(stack.contentItem, 0, 0).y;
            scene.islandRowBottom = 114;
            tryVerify(() => stack.y + card(0).mapToItem(stack.contentItem, 0, 0).y >= 114,
                      1000, "the newest popup is not hidden behind the folded island");
            verify(plainTop < 114, "the clearance is what moved it");
            // The open island reaches further down; popups move below it.
            scene.islandBottom = 300;
            tryVerify(() => stack.y + card(0).mapToItem(stack.contentItem, 0, 0).y >= 300,
                      1000, "the newest popup is not hidden behind the open island");
            // A short output still keeps the stack and its last action on screen.
            output.width = 640;
            output.height = 240;
            tryVerify(() => stack.y + stack.height <= output.height);
            tryVerify(() => stack.inputRegion.y + stack.inputRegion.height <= stack.height);
            assertInputBounds();
        }
        function test_open_island_yields_shadow_before_reading_space() {
            output.width = 640;
            output.height = 240;
            scene.islandBottom = 170;
            make(2, {urgency: 2});
            compare(stack.pad, 0);
            verify(stack.height >= 48);
            assertInputBounds();
            scene.islandBottom = 0;
            tryCompare(stack, "pad", 22);
            compare(root.popupCalls, 0);
        }
        function test_four_popups_fit_a_short_landscape_output() {
            output.width = 640;
            output.height = 240;
            make(4, {urgency: 2});
            verify(stack.y >= 0);
            verify(stack.y + stack.height <= output.height, "the last action remains inside a bounded viewport");
            const viewport = part("notificationPopupViewport");
            verify(viewport.interactive);
            verify(viewport.contentHeight > viewport.height);
            assertInputBounds();
            for (let attempt = 0; attempt < 10 && !viewport.atYEnd; ++attempt)
                swipeUp(viewport);
            tryCompare(viewport, "atYEnd", true);
            compare(root.defaultCalls, 0, "vertical drags do not activate a card");
            compare(root.actionCalls, 0, "vertical drags do not invoke buttons");
            compare(root.dismissCalls, 0);
            compare(root.popupCalls, 0, "critical popups remain until an explicit action");
            const button = findChild(card(3), "notificationAction");
            const position = button.mapToItem(viewport, 0, 0);
            verify(position.y >= 0 && position.y + button.height <= viewport.height,
                   "the final card's 48px action is fully reachable");
            assertInputBounds();
            mouseClick(button);
            compare(root.actionCalls, 1);
            compare(root.popupCalls, 1);
            compare(root.dismissCalls, 0, "an action hides the popup without dismissing history");
        }
        function test_close_hides_popup_and_preserves_history() {
            make(1);
            const toast = card(0);
            const close = findChild(toast, "notificationClose");
            verify(close !== null);
            mouseClick(close);
            verify(toast.dismissing, "button close uses the same departure lifecycle as swiping");
            compare(root.popupCalls, 0, "the popup stays alive until the departure settles");
            tryCompare(root, "popupCalls", 1);
            compare(root.dismissCalls, 0);
        }
        function test_close_with_motion_disabled_preserves_history() {
            popupTheme.motionEnabled = false;
            make(1);
            mouseClick(findChild(card(0), "notificationClose"));
            tryCompare(root, "popupCalls", 1);
            compare(root.dismissCalls, 0);
        }
        function test_close_in_flight_settles_once_on_preference_change() {
            make(1);
            const toast = card(0);
            mouseClick(findChild(toast, "notificationClose"));
            verify(toast.dismissing);
            popupTheme.motionEnabled = false;
            tryCompare(root, "popupCalls", 1);
            wait(160);
            compare(root.popupCalls, 1);
            compare(root.dismissCalls, 0);
        }
        function test_tall_card_actions_remain_reachable_without_expiring_unread() {
            output.width = 320;
            output.height = 240;
            const actions = Array.from({length: 7}, (_, index) => ({
                identifier: "action-" + index,
                text: "추가 작업 " + index,
                invoke: () => root.actionCalls++
            }));
            make(1, {actions: actions});
            const toast = card(0);
            const viewport = part("notificationPopupViewport");
            verify(toast.height > viewport.height);
            compare(toast.expiryPaused, true);
            const expiry = findChild(toast, "notificationExpiry");
            expiry.interval = 100;
            wait(150);
            compare(expiry.running, false);
            compare(root.popupCalls, 0);
            const buttons = findChild(toast, "notificationActions").children.filter(item => item.objectName === "notificationAction");
            compare(buttons.length, 7);
            for (const button of buttons) {
                verify(button.width >= 48 && button.height >= 48);
                const position = button.mapToItem(viewport.contentItem, 0, 0);
                viewport.contentY = Math.max(0, Math.min(position.y - 12, viewport.contentHeight - viewport.height));
                const shown = button.mapToItem(viewport, 0, 0);
                verify(shown.x >= 0 && shown.x + button.width <= viewport.width);
                verify(shown.y >= 0 && shown.y + button.height <= viewport.height,
                       "every wrapped action can be brought fully into view");
            }
            compare(expiry.running, false, "a card taller than the viewport stays for manual action");
            mouseClick(buttons[6]);
            tryCompare(root, "actionCalls", 1);
            compare(root.popupCalls, 1);
        }
        function test_offscreen_popup_gets_a_fresh_reading_window_when_revealed() {
            make(4);
            const viewport = part("notificationPopupViewport");
            const first = card(0);
            const last = card(3);
            const firstExpiry = findChild(first, "notificationExpiry");
            const lastExpiry = findChild(last, "notificationExpiry");
            mouseMove(stack.contentItem, stack.width - 2, stack.height - 2);
            tryCompare(firstExpiry, "running", true);
            compare(last.expiryPaused, true);
            compare(lastExpiry.running, false);
            lastExpiry.interval = 120;
            wait(180);
            compare(root.popupCalls, 0, "an unseen popup has not used its reading time");
            viewport.contentY = viewport.contentHeight - viewport.height;
            tryCompare(last, "expiryPaused", false);
            tryCompare(lastExpiry, "running", true);
            compare(root.popupCalls, 0, "revealing the card starts a new timer");
            tryCompare(root, "popupCalls", 1, 1000);
            compare(center.popups.length, 3);
            compare(root.defaultCalls, 0);
            compare(root.dismissCalls, 0);
        }
        function test_horizontal_swipe_in_scrollable_stack_only_hides_popup_data() {
            return [{tag: "motion", reduced: false}, {tag: "reduced-motion", reduced: true}];
        }
        function test_horizontal_swipe_in_scrollable_stack_only_hides_popup(data) {
            popupTheme.reducedMotion = data.reduced;
            make(4, {urgency: 2});
            const viewport = part("notificationPopupViewport");
            const toast = card(0);
            const point = toast.mapToItem(viewport, 0, 36);
            const finger = touchEvent(viewport);
            finger.press(0, viewport, point.x + 220, point.y).commit();
            try {
                finger.move(0, viewport, point.x + 180, point.y).commit();
                wait(30);
                finger.move(0, viewport, point.x + 60, point.y).commit();
                wait(30);
                if (data.reduced) compare(toast.dragOffset, 0);
                else verify(toast.dragOffset < -100);
            } finally {
                finger.release(0, viewport, point.x + 60, point.y).commit();
            }
            tryCompare(root, "popupCalls", 1);
            compare(center.popups.length, 3);
            compare(root.dismissCalls, 0, "swiping preserves the notification's history entry");
            compare(root.defaultCalls, 0);
            compare(root.actionCalls, 0);
            compare(viewport.contentY, 0, "horizontal swiping does not scroll the stack");
        }
        // C4: an arrival or a dismissal must not rebuild the other cards.
        function test_arrival_preserves_scrolled_reader_but_not_top() {
            output.width = 360;
            output.height = 300;
            make(5, {urgency: 2});
            const viewport = part("notificationPopupViewport");
            const reading = card(2);
            viewport.contentY = reading.y + stack.pad + 12;
            const before = reading.mapToItem(viewport, 0, 0).y;
            const arrival = createTemporaryObject(noteComponent, root, {urgency: 2});
            center.popups = [arrival].concat(center.popups);
            tryCompare(part("notificationPopupCards"), "count", 6);
            tryVerify(() => Math.abs(reading.mapToItem(viewport, 0, 0).y - before) < 1);
            compare(card(3), reading);
            center.forgetPopup(arrival);
            tryVerify(() => Math.abs(reading.mapToItem(viewport, 0, 0).y - before) < 1);
            viewport.contentY = viewport.originY;
            const newest = createTemporaryObject(noteComponent, root, {urgency: 2});
            center.popups = [newest].concat(center.popups);
            wait(100);
            compare(viewport.contentY, viewport.originY);
            compare(card(0).note, newest);
            compare(root.popupCalls, 0);
            compare(root.dismissCalls, 0);
        }
        function test_burst_removes_first_anchor_without_moving_surviving_reader() {
            output.height = 700;
            popupTheme.motionEnabled = false;
            make(8, {urgency: 2});
            const viewport = part("notificationPopupViewport");
            const column = part("notificationPopupColumn");
            const first = card(2), survivor = card(3);
            viewport.contentY = first.y + stack.pad + 12;
            const before = survivor.mapToItem(viewport, 0, 0).y;
            verify(before >= 0 && before < viewport.height);
            const arrival = createTemporaryObject(noteComponent, root, {urgency: 2});
            center.popups = [arrival].concat(center.popups);
            // Force an intermediate layout without letting the owned timer run.
            column.forceLayout();
            center.forgetPopup(first.note);
            column.forceLayout();
            tryVerify(() => Math.abs(survivor.mapToItem(viewport, 0, 0).y - before) < 1);
            compare(card(3),survivor);
            compare(root.popupCalls,0);
            compare(root.dismissCalls,0);
        }
        function test_new_popup_keeps_existing_card_and_reading_time() {
            output.height = 700;
            make(1);
            mouseMove(stack.contentItem, stack.width - 2, stack.height - 2);
            const first = card(0);
            first.finishEntrance();
            const expiry = findChild(first, "notificationExpiry");
            tryCompare(expiry, "running", true);
            expiry.interval = 600;
            expiry.restart();
            wait(350);
            const arriving = createTemporaryObject(noteComponent, root, {});
            center.popups = [arriving].concat(center.popups);
            wait(0);
            compare(part("notificationPopupCards").count, 2);
            compare(card(1), first, "the earlier card is the same instance");
            compare(first.arriving, false, "the earlier card does not replay its entrance");
            verify(card(0).note === arriving);
            compare(first.expiryPaused, false, "both cards fit, so the reading window continues");
            // About 250 ms of the earlier card's reading time remain, not 600.
            tryCompare(root, "popupCalls", 1, 450);
            compare(center.popups.length, 1);
            compare(center.popups[0], arriving, "only the earlier popup expired");
            const survivor = card(0);
            verify(survivor.note === arriving);
        }
        function test_replacement_refreshes_only_its_own_reading_window() {
            output.height = 700;
            popupTheme.motionEnabled = false;
            make(2);
            mouseMove(stack.contentItem, stack.width - 2, stack.height - 2);
            const first = card(0), second = card(1);
            const firstExpiry = findChild(first, "notificationExpiry");
            const secondExpiry = findChild(second, "notificationExpiry");
            tryCompare(firstExpiry, "running", true);
            tryCompare(secondExpiry, "running", true);
            center.arrivalOrder = ({[first.note.id]: 1, [second.note.id]: 2});
            firstExpiry.interval = 1000;
            secondExpiry.interval = 1000;
            firstExpiry.restart();
            secondExpiry.restart();
            wait(600);
            first.note.summary = "새 메시지";
            center.arrivalOrder = Object.assign({}, center.arrivalOrder, {[first.note.id]: 3});
            tryCompare(root, "popupCalls", 1, 700);
            compare(center.popups.length, 1);
            verify(center.popups[0] === first.note, "the unchanged sibling expires first");
            compare(card(0), first, "replacement reuses the visible delegate");
            tryCompare(root, "popupCalls", 2, 1500);
        }
        function test_reused_notification_id_does_not_inherit_dismissal() {
            output.height = 700;
            make(2, {urgency: 2});
            const old = card(0);
            const original = old.note;
            const sibling = card(1);
            const siblingNote = sibling.note;
            const replacement = createTemporaryObject(noteComponent, root, {urgency: 2, summary: "새 알림"});
            verify(replacement !== null);
            replacement.id = original.id;
            mouseClick(findChild(old, "notificationClose"));
            verify(old.dismissing);
            compare(root.popupCalls, 0);
            center.popups = [replacement, siblingNote];
            tryVerify(() => card(0) && card(0).note === replacement);
            verify(card(0) !== old);
            verify(!card(0).dismissing);
            compare(card(1), sibling);
            original.closed();
            wait(200);
            compare(root.popupCalls, 0, "old dismissal cannot hide the replacement");
            compare(center.popups.length, 2);
            compare(card(0).note, replacement);
            mouseClick(findChild(card(0), "notificationClose"));
            tryCompare(root, "popupCalls", 1);
            compare(center.popups.length, 1);
            compare(center.popups[0], siblingNote);
            compare(card(0), sibling);
        }
        function test_dismissal_keeps_other_cards_mid_swipe() {
            make(3, {urgency: 2});
            const second = card(1);
            second.restingOffset = 40;
            center.popups = center.popups.filter((note, index) => index !== 0);
            wait(0);
            compare(card(0), second, "the remaining card survives a sibling's removal");
            compare(second.restingOffset, 40, "its gesture state is kept");
        }
        function test_resize_and_removal_clamp_scroll_and_input_region() {
            output.width = 640;
            output.height = 240;
            make(4, {urgency: 2});
            const viewport = part("notificationPopupViewport");
            viewport.contentY = viewport.contentHeight - viewport.height;
            assertInputBounds();
            center.popups = [center.popups[0]];
            output.width = 320;
            output.height = 640;
            tryCompare(viewport, "contentY", 0);
            tryCompare(viewport, "interactive", false);
            verify(stack.x >= 0 && stack.x + stack.width <= output.width);
            verify(stack.y + stack.height <= output.height);
            assertInputBounds();
            compare(stack.inputRegion.y, stack.pad);
            compare(stack.inputRegion.y + stack.inputRegion.height, stack.height - stack.pad);
        }
    }
}
