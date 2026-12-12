// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtTest
import "shell" as Shell
import "shell/motion.js" as Motion

// PointerPull keeps every scrolling ancestor still while a control is held,
// releases each lock exactly once, and bounds the painted pull.
Item {
    id: root
    width: 480
    height: 480
    TestTheme { id: sampleTheme }
    TestTheme {
        id: buttonTheme
        animationsEnabled: true
        property var requests: ({count: 0})
        function resolveMotionProfile(channel) {
            requests.count++;
            return Motion.resolve(buttonTheme, channel);
        }
    }
    Component {
        id: touchFactory
        Shell.TouchButton { theme: buttonTheme; width: 120; height: 60; text: "누르기" }
    }

    Item {
        id: outerView
        objectName: "outerView"
        width: 480
        height: 480
        property int acquired: 0
        property int released: 0
        property var modes: []
        function acquireScrollLock(waitForHold) { acquired++; modes = modes.concat([waitForHold]); return acquired; }
        function releaseScrollLock(token) { if (token > 0) released++; }
        Item {
            id: innerView
            width: 480
            height: 480
            property int acquired: 0
            property int released: 0
            function acquireScrollLock(waitForHold) { acquired++; return acquired; }
            function releaseScrollLock(token) { if (token > 0) released++; }
            Item {
                id: host
                width: 480
                height: 480
            }
        }
    }

    Component {
        id: buttonComponent
        Button {
            id: button
            x: 140
            y: 140
            width: 120
            height: 60
            text: "누르기"
            focusPolicy: Qt.StrongFocus
            property alias pull: pull
            Shell.PointerPull {
                id: pull
                control: button
                theme: sampleTheme
                pressed: button.pressed
            }
        }
    }

    TestCase {
        name: "PointerPull"
        when: windowShown
        property var button: null

        function init() {
            sampleTheme.animationsEnabled = true;
            sampleTheme.reducedMotion = false;
            sampleTheme.motionStrength = 1;
            outerView.acquired = 0;
            outerView.released = 0;
            outerView.modes = [];
            innerView.acquired = 0;
            innerView.released = 0;
            root.forceActiveFocus();
            button = createTemporaryObject(buttonComponent, host);
            verify(button !== null);
            waitForRendering(button);
        }
        function cleanup() {
            // Leave no pointer held for the next case.
            mouseRelease(root, 470, 470);
        }
        function center() { return Qt.point(button.width / 2, button.height / 2); }

        function test_button_resolves_one_profile_and_resets_pull_on_policy_change() {
            buttonTheme.requests.count = 0;
            const sample = createTemporaryObject(touchFactory, root);
            verify(!!sample);
            const pull = findChild(sample, "pressPointerPull");
            verify(!!pull);
            compare(buttonTheme.requests.count, 1);
            mousePress(sample, 20, 30);
            mouseMove(sample, 45, 30);
            tryVerify(() => pull.offset.x > 0);
            try {
                buttonTheme.reducedMotion = true;
                compare(pull.offset, Qt.point(0, 0));
                compare(sample.background.animatePress, false);
                compare(pull.holding, true);
            } finally {
                mouseRelease(sample, 45, 30);
                buttonTheme.reducedMotion = false;
            }
            tryCompare(pull, "holding", false);
            tryCompare(sample.background, "animatePress", true);
        }

        function test_contact_gradients_exist_only_while_painted() {
            const sample = createTemporaryObject(touchFactory, root);
            verify(!!sample);
            const rim = findChild(sample, "pressTactileRim");
            const side = findChild(sample, "pressContactRim");
            verify(!!rim && !!side);
            verify(!rim.gradient && !side.gradient);
            compare(sample.background.ripplePose.radius, 0);
            mousePress(sample, 10, 30);
            tryVerify(() => rim.visible && !!rim.gradient && side.visible && !!side.gradient);
            compare(rim.radius, sample.background.radius - 1);
            compare(side.radius, rim.radius);
            mouseRelease(sample, 10, 30);
            mouseMove(root, 470, 470);
            tryVerify(() => !rim.gradient && !side.gradient);
        }

        function test_hold_locks_each_ancestor_once_and_takes_focus() {
            verify(!button.activeFocus);
            mousePress(button);
            verify(button.pull.holding);
            compare(outerView.acquired, 1);
            compare(innerView.acquired, 1);
            compare(outerView.modes, [false], "a following control may wait to tell a hold from a scroll");
            verify(button.activeFocus, "the held control takes focus");
            mouseMove(button, center().x + 2, center().y + 1);
            compare(outerView.acquired, 1, "moving does not stack locks");
            mouseRelease(button);
            verify(!button.pull.holding);
            compare(outerView.released, 1);
            compare(innerView.released, 1);
        }

        function test_pull_is_bounded_and_follows_the_direction() {
            mousePress(button);
            mouseMove(button, center().x + 400, center().y, -1);
            const limit = button.pull.limit;
            verify(limit > 0, "the test theme moves");
            verify(button.pull.offset.x > 0, "pulled toward the finger");
            verify(Math.hypot(button.pull.offset.x, button.pull.offset.y) <= limit + 0.001,
                   "the pull stays within " + limit + " px");
            compare(button.pull.contactPosition.x, 0.5);
            mouseRelease(root, button.x + center().x + 400, button.y + center().y);
            tryCompare(button.pull, "activeMotion", false);
            compare(button.pull.offset, Qt.point(0, 0));
            compare(outerView.released, 1);
        }

        function test_reduced_motion_still_holds_but_does_not_move() {
            sampleTheme.reducedMotion = true;
            mousePress(button);
            verify(!button.pull.available);
            verify(button.pull.holding, "scrolling still holds still without motion");
            mouseMove(button, center().x + 40, center().y + 40);
            compare(button.pull.offset, Qt.point(0, 0));
            mouseRelease(button);
            compare(outerView.acquired, 1);
            compare(outerView.released, 1);
        }

        function test_disabling_while_held_releases_once() {
            mousePress(button);
            mouseMove(button, center().x + 20, center().y);
            button.enabled = false;
            verify(!button.pull.holding);
            compare(button.pull.offset, Qt.point(0, 0));
            compare(outerView.released, 1);
            mouseRelease(button);
            button.enabled = true;
            compare(outerView.released, 1, "no second release");
            compare(outerView.acquired, 1);
        }

        function test_hiding_while_held_releases_once() {
            mousePress(button);
            button.visible = false;
            verify(!button.pull.holding);
            mouseRelease(root, 470, 470);
            button.visible = true;
            compare(outerView.acquired, 1);
            compare(outerView.released, 1);
        }

        function test_reappearing_host_does_not_reacquire_retired_contact() {
            // Preserve the old control observation artificially, rather than
            // depending on a platform's ordering of hide and cancel events.
            button.down = true;
            button.pull.pressed = true;
            verify(button.pull.contact);
            verify(button.pull.holding);
            compare(outerView.acquired,1);
            button.visible = false;
            verify(button.pull.retiredContact);
            compare(outerView.released,1);
            button.visible = true;
            verify(button.pull.contact);
            verify(!button.pull.holding);
            compare(outerView.acquired,1);
            button.pull.pressed = false;
            verify(!button.pull.retiredContact);
            button.pull.pressed = true;
            verify(button.pull.holding);
            compare(outerView.acquired,2);
            button.pull.pressed = false;
            button.down = false;
            compare(outerView.released,2);
            compare(innerView.acquired,innerView.released);
        }
        function test_destroying_while_held_releases_the_lock() {
            mousePress(button);
            compare(outerView.acquired, 1);
            button.destroy();
            tryCompare(outerView, "released", 1);
            compare(innerView.released, 1);
            button = null;
        }

        function test_reparent_during_hold_releases_original_ancestors() {
            mousePress(button);
            compare(outerView.acquired,1);
            compare(innerView.acquired,1);
            button.parent=outerView;
            tryCompare(outerView,"released",1);
            tryCompare(innerView,"released",1);
            verify(!button.pull.holding);
            mouseRelease(button);
            compare(outerView.released,1);
            compare(innerView.released,1);
            mousePress(button);
            tryCompare(outerView,"acquired",2);
            compare(innerView.acquired,1);
            mouseRelease(button);
            compare(outerView.released,2);
        }
        function test_slider_mode_takes_the_finger_at_once() {
            button.pull.follows = false;
            mousePress(button);
            compare(outerView.modes, [true]);
            mouseMove(button, center().x + 30, center().y);
            compare(button.pull.offset, Qt.point(0, 0), "a slider moves itself");
            mouseRelease(button);
            compare(outerView.released, 1);
        }

        function test_painted_press_without_contact_does_not_lock() {
            // A preview may paint a button pressed without anyone holding it.
            button.pull.pressed = true;
            button.pull.pressed = Qt.binding(() => button.pressed);
            compare(outerView.acquired, 0);
            verify(!button.pull.holding);
            verify(!button.activeFocus);
        }

        function test_repeated_presses_stay_balanced() {
            for (let index = 0; index < 4; index++) {
                mousePress(button);
                mouseRelease(button);
            }
            compare(outerView.acquired, 4);
            compare(outerView.released, 4);
            compare(innerView.acquired, innerView.released);
        }
    }
}
