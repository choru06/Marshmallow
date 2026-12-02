// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 640
    height: 800
    property int defaultCalls: 0
    property int actionCalls: 0
    property int dismissCalls: 0

    QtObject {
        id: notificationTheme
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
        property bool fades: false
        property real motionStrength: 1
        property real travel: 12
        property int radius: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? ms : 0; }
    }
    QtObject {
        id: notificationCenter
        property var list: []
        function clean(text) { return text || ""; }
        function iconFor(note) { return ""; }
        function age(note, date) { return "방금"; }
        function clearAll() { list = []; }
    }
    QtObject {
        id: notificationState
        property var theme: notificationTheme
        property var notify: notificationCenter
        property var clock: ({date: new Date()})
        property string page: "notifications"
    }
    function note(id) {
        return {
            id: id || 1, urgency: 1, appName: "알림 테스트", summary: "완료한 작업",
            body: "알림을 옆으로 밀거나 세로로 스크롤하세요.", image: "", expireTimeout: 2,
            actions: [
                {identifier: "default", text: "열기", invoke: () => root.defaultCalls++},
                {identifier: "reply", text: "답장", invoke: () => root.actionCalls++}
            ],
            dismiss: function() {
                root.dismissCalls++;
                notificationCenter.list = notificationCenter.list.filter(item => item.id !== this.id);
            }
        };
    }
    Component {
        id: cardComponent
        Shell.ToastCard { x: 30; y: 30; width: 380; theme: notificationTheme; center: notificationCenter; note: root.note(1) }
    }
    Component {
        id: historyComponent
        Shell.Notifications { x: 30; y: 30; width: 380; height: 380; stateModel: notificationState }
    }
    SignalSpy { id: swiped; signalName: "swiped" }
    SignalSpy { id: expired; signalName: "expired" }
    SignalSpy { id: closeRequested; signalName: "closeRequested" }

    TestCase {
        name: "NotificationGestures"
        when: windowShown

        function init() {
            notificationTheme.motionEnabled = true;
            notificationTheme.reducedMotion = false;
            notificationTheme.touchGesturesEnabled = true;
            notificationTheme.travel = 12;
            root.defaultCalls = 0;
            root.actionCalls = 0;
            root.dismissCalls = 0;
            notificationCenter.list = [];
            notificationState.page = "notifications";
            swiped.clear();
            expired.clear();
            closeRequested.clear();
            mouseMove(root, 620, 780);
        }
        function makeCard(properties) {
            const card = createTemporaryObject(cardComponent, root, properties || {});
            verify(card !== null);
            waitForRendering(card);
            swiped.target = card;
            expired.target = card;
            closeRequested.target = card;
            return card;
        }
        function horizontalDrag(card, startX, endX) {
            const seq = touchEvent(card);
            seq.press(0, card, startX, 34).commit();
            seq.move(0, card, startX + (endX - startX) / 3, 35).commit();
            wait(35);
            seq.move(0, card, endX, 35).commit();
            wait(35);
            seq.release(0, card, endX, 35).commit();
        }

        function test_touch_tracks_finger_then_commits_without_activation() {
            const card = makeCard();
            const seq = touchEvent(card);
            seq.press(0, card, 90, 36).commit();
            seq.move(0, card, 130, 37).commit();
            wait(20);
            seq.move(0, card, 260, 37).commit();
            wait(20);
            verify(card.dragOffset > 140, "card follows the finger before release");
            compare(swiped.count, 0);
            seq.release(0, card, 260, 37).commit();
            tryCompare(swiped, "count", 1);
            compare(root.defaultCalls, 0, "swipe must not open a notification");
            compare(root.actionCalls, 0);
        }

        function test_swipe_started_on_action_does_not_invoke_it() {
            const card = makeCard();
            const action = findChild(card, "notificationAction");
            const start = action.mapToItem(card, action.width / 2, action.height / 2);
            const seq = touchEvent(card);
            seq.press(0, card, start.x, start.y).commit();
            seq.move(0, card, start.x + 40, start.y).commit();
            wait(30);
            seq.move(0, card, start.x + 150, start.y).commit();
            wait(30);
            seq.release(0, card, start.x + 150, start.y).commit();
            tryCompare(swiped, "count", 1);
            compare(root.actionCalls, 0, "drag release never clicks the action underneath");
            compare(root.defaultCalls, 0);
        }

        function test_short_drag_returns_without_action() {
            const card = makeCard();
            const seq = touchEvent(card);
            seq.press(0, card, 90, 36).commit();
            seq.move(0, card, 115, 36).commit();
            wait(80);
            seq.move(0, card, 134, 36).commit();
            wait(80);
            verify(card.dragOffset > 20);
            seq.release(0, card, 134, 36).commit();
            tryCompare(card, "dragOffset", 0);
            compare(swiped.count, 0);
            compare(root.defaultCalls, 0);
            mouseClick(card, 100, 36);
            compare(root.defaultCalls, 1, "a fresh tap works after cancellation");
        }

        function test_animated_cancellation_returns_to_rest() {
            notificationTheme.motionEnabled = true;
            notificationTheme.travel = 12;
            const card = makeCard();
            const seq = touchEvent(card);
            seq.press(0, card, 90, 36).commit();
            seq.move(0, card, 115, 36).commit();
            wait(30);
            seq.move(0, card, 134, 36).commit();
            wait(30);
            seq.release(0, card, 134, 36).commit();
            verify(card.dragOffset > 0, "the return starts from the released position");
            tryCompare(card, "dragOffset", 0, 1000);
            compare(swiped.count, 0);
            compare(root.defaultCalls, 0);
        }

        function test_actions_and_close_have_large_touch_targets() {
            const card = makeCard();
            const close = findChild(card, "notificationClose");
            const action = findChild(card, "notificationAction");
            verify(close.width >= 48 && close.height >= 48);
            verify(action.width >= 48 && action.height >= 48);
            mouseClick(action);
            compare(root.actionCalls, 1);
            compare(root.defaultCalls, 0);
            mouseClick(close);
            compare(closeRequested.count, 1);
            compare(root.defaultCalls, 0);
        }

        function test_actions_wrap_on_narrow_cards() {
            const value = root.note(1);
            value.actions = Array.from({length: 5}, (_, index) => ({
                identifier: "action-" + index, text: "추가 작업 " + index, invoke: () => {}
            }));
            const card = makeCard({width: 280, note: value});
            const flow = findChild(card, "notificationActions");
            const buttons = flow.children.filter(child => child.objectName === "notificationAction");
            compare(buttons.length, 5);
            for (const button of buttons) {
                verify(button.width >= 48 && button.height >= 48);
                verify(button.x + button.width <= flow.width + 1);
            }
            verify(buttons[4].y > buttons[0].y, "many actions wrap instead of shrinking targets");
        }

        function test_disabling_swipes_preserves_buttons_and_touch_timeout_pause() {
            notificationTheme.touchGesturesEnabled = false;
            const card = makeCard({floating: true});
            horizontalDrag(card, 90, 270);
            compare(swiped.count, 0);
            compare(root.defaultCalls, 0);
            mouseClick(findChild(card, "notificationAction"));
            compare(root.actionCalls, 1);
            const seq = touchEvent(card);
            seq.press(0, card, 100, 36).commit();
            tryCompare(card, "interacting", true);
            compare(findChild(card, "notificationExpiry").running, false);
            seq.release(0, card, 100, 36).commit();
        }

        function test_popup_expiry_waits_for_touch_and_restarts_after_release() {
            const card = makeCard({floating: true});
            const timer = findChild(card, "notificationExpiry");
            timer.interval = 120;
            verify(timer.running);
            const seq = touchEvent(card);
            seq.press(0, card, 100, 36).commit();
            tryCompare(card, "interacting", true);
            compare(timer.running, false);
            wait(250);
            compare(expired.count, 0);
            seq.release(0, card, 100, 36).commit();
            tryCompare(card, "interacting", false);
            tryCompare(expired, "count", 1, 1000);
        }

        function test_critical_popup_has_no_automatic_expiry() {
            const value = root.note(1);
            value.urgency = 2;
            const card = makeCard({floating: true, note: value});
            const timer = findChild(card, "notificationExpiry");
            compare(timer.running, false);
        }

        function test_reduced_motion_commits_without_exit_slide() {
            notificationTheme.motionEnabled = true;
            notificationTheme.reducedMotion = true;
            notificationTheme.travel = 12;
            const card = makeCard();
            compare(card.moving, false);
            horizontalDrag(card, 260, 70);
            compare(swiped.count, 1, "reduced motion does not wait for positional animation");
            compare(card.dragOffset, 0, "no positional movement in reduced motion");
        }

        function test_history_vertical_flick_scrolls_without_dismiss_or_activation() {
            notificationCenter.list = [root.note(1), root.note(2), root.note(3), root.note(4), root.note(5)];
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            verify(list.contentHeight > list.height);
            const seq = touchEvent(list);
            seq.press(0, list, 150, 240).commit();
            seq.move(0, list, 153, 190).commit();
            wait(30);
            seq.move(0, list, 155, 90).commit();
            seq.release(0, list, 155, 90).commit();
            tryVerify(() => list.contentY > 40);
            compare(root.dismissCalls, 0);
            compare(root.defaultCalls, 0);
            compare(notificationState.page, "notifications");
            compare(notificationCenter.list.length, 5);
        }

        function test_history_horizontal_swipe_dismisses_only_its_note() {
            notificationCenter.list = [root.note(1), root.note(2), root.note(3)];
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            const first = list.itemAtIndex(0);
            verify(first !== null);
            horizontalDrag(first, 260, 60);
            tryCompare(root, "dismissCalls", 1);
            compare(notificationCenter.list.length, 2);
            compare(notificationCenter.list[0].id, 2);
            compare(root.defaultCalls, 0);
            compare(notificationState.page, "notifications");
        }
    }
}
