// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

// The mouse and touchpad card of the control center. Its helper is the
// Process stand-in here, so no file is read or written and no compositor is
// asked; the tests print what standalone/pointer_settings.py would print.
// The helper itself is tests/test_pointer_settings.py, how its lines are read
// and worded tests/test_pointer_settings_logic.js.
Item {
    id: root
    width: 480
    height: 1100

    Shell.Config { id: config }
    Component {
        id: cardComponent
        Shell.PointerSettingsCard {
            width: 420
            theme: config
            script: "/fixture/pointer_settings.py"
        }
    }

    TestCase {
        id: test
        name: "PointerSettingsCard"
        when: windowShown

        readonly property string revision: "ab".repeat(32)
        readonly property string next: "cd".repeat(32)
        readonly property var toggles: ["pointerTapToClick", "pointerNaturalScroll", "pointerDisableWhileTyping",
                                        "pointerTouchpadGestures", "pointerLeftHanded"]

        // A helper's exit is noticed on the next turn; let it finish first.
        function cleanup() { wait(0); }

        function part(owner, name) {
            const item = findChild(owner, name);
            verify(item, name);
            return item;
        }
        function values(change) {
            return Object.assign({touchpad_gestures: true, natural_scroll: true, tap_to_click: true,
                                  disable_while_typing: true, left_handed: false, accel_speed: 0,
                                  accel_profile: "adaptive"}, change || {});
        }
        // What a new install leaves: three keys written, the rest left to each device.
        function sources(change) {
            return Object.assign({touchpad_gestures: "config", natural_scroll: "config", tap_to_click: "config",
                                  disable_while_typing: "device", left_handed: "device", accel_speed: "device",
                                  accel_profile: "device"}, change || {});
        }
        function written() {
            const all = {};
            for (const key in values()) all[key] = "config";
            return all;
        }
        function reply(change) {
            return Object.assign({ok: true, values: values(), sources: sources(), revision: revision, writable: true,
                                  reason: "", accepted: true, path: "/test-config/marshmallow/compositor.toml"},
                                 change || {});
        }
        function line(kind, change) {
            return JSON.stringify(Object.assign({ok: true, event: kind, values: values(), sources: sources(),
                                                 revision: next}, change || {}));
        }
        // `get` printed `value` and ended.
        function answerRead(card, value) {
            const reader = part(card, "bridgeWorker");
            tryVerify(() => reader.running, 2000, "a read is waiting");
            compare(reader.command, ["python3", "-B", "/fixture/pointer_settings.py", "get"]);
            reader.stdout.text = JSON.stringify(value);
            reader.stdout.streamFinished();
            reader.running = false;
            reader.exited(value.ok ? 0 : 1, 0);
            tryVerify(() => !card.busy, 2000, "the read ended");
        }
        function shownCard(value) {
            const card = createTemporaryObject(cardComponent, root, {requested: true});
            verify(card);
            answerRead(card, value === undefined ? reply() : value);
            // The rows have their places before anything is pressed or measured.
            if (card.known !== null) tryVerify(() => part(card, "pointerReset").y > 100, 2000, "the card is laid out");
            return card;
        }
        // The `set` or `reset` that is running, as the words after the script.
        function asked(card) {
            const worker = part(card, "pointerWorker");
            verify(card.changing && worker.running, "a change is running");
            compare(worker.command.slice(0, 3), ["python3", "-B", "/fixture/pointer_settings.py"]);
            verify(worker.stdinEnabled, "it can be answered");
            return worker.command.slice(3);
        }
        function says(card, text) { part(card, "pointerWorker").stdout.read(text); }
        function ends(card, code) {
            const worker = part(card, "pointerWorker");
            worker.running = false;
            worker.exited(code, 0);
        }
        function press(item) {
            verify(item.visible && item.enabled, item.objectName + " can be pressed");
            item.forceActiveFocus(Qt.TabFocusReason);
            verify(item.activeFocus, item.objectName + " has focus");
            wait(20);
            keyClick(Qt.Key_Space);
        }
        function pending(card, change, guard) {
            says(card, line("pending", {values: values(change), seconds: 10, guard: guard}));
            verify(card.deciding, "the change waits for an answer");
            verify(part(card, "pointerDecision").visible);
            // The safe answer is the one under Enter and Space.
            tryVerify(() => part(card, "pointerRevert").activeFocus, 2000, "focus is on the safe answer");
        }

        function test_reads_once_it_is_shown_and_shows_what_the_file_says() {
            const card = createTemporaryObject(cardComponent, root, {});
            verify(card);
            wait(0);
            verify(!part(card, "bridgeWorker").running, "a closed card asks nothing");
            card.requested = true;
            verify(part(card, "pointerSettingsWaiting").visible);
            verify(!part(card, "pointerTouchpadGroup").visible, "nothing is shown before it is known");
            answerRead(card, reply({values: values({tap_to_click: false, accel_speed: 0.35, accel_profile: "flat"})}));

            verify(!part(card, "pointerSettingsWaiting").visible);
            verify(part(card, "pointerTouchpadGroup").visible && part(card, "pointerMouseGroup").visible);
            compare(part(card, "pointerTapToClick").current, false);
            compare(part(card, "pointerNaturalScroll").current, true);
            compare(part(card, "pointerDisableWhileTyping").current, true);
            compare(part(card, "pointerTouchpadGestures").current, true);
            compare(part(card, "pointerLeftHanded").current, false);
            fuzzyCompare(part(card, "pointerSpeed").value, 0.35, 0.0001);
            compare(part(card, "pointerAccelProfile").current, "flat");
            for (const name of toggles) verify(part(card, name).enabled, name);
            verify(part(card, "pointerSpeed").enabled && part(card, "pointerAccelProfile").enabled);
            verify(!part(card, "pointerSettingsBlocked").visible);
            verify(!part(card, "pointerSettingsMessage").visible);
            // Four keys are not in the file yet: what is shown for them is only the usual value.
            verify(part(card, "pointerSettingsUnset").visible);
            verify(!part(card, "pointerDecision").visible);
            verify(!part(card, "pointerWorker").running, "looking changes nothing");
        }

        function test_a_plain_change_is_asked_with_the_revision_and_shown_at_once() {
            const card = shownCard();
            const row = part(card, "pointerNaturalScroll");
            mouseClick(row);
            compare(asked(card), ["set", '{"natural_scroll":false}', "--expected", revision, "--interactive"]);
            compare(row.current, false, "the switch does not wait for the helper");
            for (const name of toggles) verify(!part(card, name).enabled, name + " waits for this change");
            const reset = part(card, "pointerReset");
            verify(!reset.enabled);
            compare(reset.disabledReason, "바꾸는 중이에요.");

            says(card, line("applied", {values: values({natural_scroll: false}), reload: "confirmed"}));
            compare(card.known.revision, next);
            compare(part(card, "pointerSettingsMessage").text, "바꿨어요.");
            verify(!card.deciding && !part(card, "pointerDecision").visible);
            ends(card, 0);
            tryVerify(() => !card.changing);
            compare(row.current, false);
            verify(row.enabled);
            wait(0);
            verify(!part(card, "bridgeWorker").running, "a reported change is not read again");
            compare(part(card, "pointerWorker").writes, [], "nothing was asked, so nothing is answered");

            // The next change is held against the file as it is now.
            press(row);
            compare(asked(card), ["set", '{"natural_scroll":true}', "--expected", next, "--interactive"]);
            says(card, line("applied", {revision: revision}));
            ends(card, 0);
            tryVerify(() => !card.changing);
        }

        function test_a_risky_change_stays_only_when_it_is_kept() {
            const card = shownCard();
            const row = part(card, "pointerLeftHanded");
            const worker = part(card, "pointerWorker");
            press(row);
            compare(asked(card), ["set", '{"left_handed":true}', "--expected", revision, "--interactive"]);
            pending(card, {left_handed: true}, ["left_handed"]);
            verify(part(card, "pointerDecisionText").text.startsWith("마우스 좌우 버튼을 바꿨어요."));
            verify(card.remaining === 10 || card.remaining === 9);
            compare(part(card, "pointerDecisionCountdown").text, card.remaining + "초 남았어요.");
            compare(row.current, true, "the change is in effect while it waits");
            verify(!row.enabled, "nothing else changes meanwhile");
            compare(worker.writes, []);

            press(part(card, "pointerKeep"));
            compare(worker.writes, ["KEEP\n"]);
            verify(!card.deciding, "the question is answered once");
            verify(!card.answer(false) && !card.answer(true));
            compare(worker.writes, ["KEEP\n"]);

            says(card, line("kept", {values: values({left_handed: true})}));
            compare(part(card, "pointerSettingsMessage").text, "바꾼 설정을 유지했어요.");
            ends(card, 0);
            tryVerify(() => !card.changing);
            compare(row.current, true);
            // The buttons are gone; the keyboard is back where it came from.
            tryVerify(() => row.activeFocus, 2000, "focus returned to the switch");
            worker.writes = [];
        }

        function test_revert_and_silence_put_the_old_values_back() {
            const card = shownCard();
            const row = part(card, "pointerTapToClick");
            const worker = part(card, "pointerWorker");
            press(row);
            compare(asked(card), ["set", '{"tap_to_click":false}', "--expected", revision, "--interactive"]);
            pending(card, {tap_to_click: false}, ["tap_to_click"]);
            verify(part(card, "pointerDecisionText").text.startsWith("탭으로 클릭을 껐어요."));
            compare(row.current, false);
            keyClick(Qt.Key_Space);
            compare(worker.writes, ["REVERT\n"]);
            verify(!card.deciding);
            says(card, line("reverted", {cause: "requested"}));
            compare(part(card, "pointerSettingsMessage").text, "원래 설정으로 되돌렸어요.");
            ends(card, 0);
            tryVerify(() => !card.changing);
            compare(row.current, true);
            tryVerify(() => row.activeFocus, 2000, "focus returned to the switch");
            worker.writes = [];

            // Nobody answers: the helper puts the old speed back by itself.
            const speed = part(card, "pointerSpeed");
            speed.settled(0.9);
            compare(asked(card), ["set", '{"accel_speed":0.9}', "--expected", next, "--interactive"]);
            fuzzyCompare(speed.value, 0.9, 0.0001);
            pending(card, {accel_speed: 0.9}, ["accel_speed"]);
            verify(part(card, "pointerDecisionText").text.startsWith("포인터 속도를 크게 바꿨어요."));
            says(card, line("reverted", {cause: "timeout", revision: revision}));
            verify(!card.deciding && !part(card, "pointerDecision").visible);
            verify(part(card, "pointerSettingsMessage").text.startsWith("유지를 누르지 않아"));
            ends(card, 0);
            tryVerify(() => !card.changing);
            fuzzyCompare(speed.value, 0, 0.0001);
            compare(worker.writes, [], "silence is not an answer");
        }

        function test_keep_counts_only_while_the_seconds_are_shown() {
            const card = shownCard();
            const worker = part(card, "pointerWorker");
            press(part(card, "pointerLeftHanded"));
            pending(card, {left_handed: true}, ["left_handed"]);
            card.deadline = Date.now() + 2900;
            tryCompare(card, "remaining", 3, 2000);
            compare(part(card, "pointerDecisionCountdown").text, "3초 남았어요.");
            // The time is up here; the helper is about to say so itself.
            card.deadline = Date.now() - 1;
            tryVerify(() => !card.deciding, 2000);
            verify(!part(card, "pointerDecision").visible);
            verify(!card.answer(true), "a late keep is not sent");
            compare(worker.writes, []);
            says(card, line("reverted", {cause: "timeout", revision: revision}));
            ends(card, 0);
            tryVerify(() => !card.changing);
            compare(part(card, "pointerLeftHanded").current, false);
        }

        function test_leaving_answers_revert() {
            const card = shownCard();
            const worker = part(card, "pointerWorker");
            press(part(card, "pointerLeftHanded"));
            pending(card, {left_handed: true}, ["left_handed"]);
            card.requested = false;
            compare(worker.writes, ["REVERT\n"]);
            verify(!card.deciding);
            says(card, line("reverted", {cause: "requested", revision: revision}));
            ends(card, 0);
            tryVerify(() => !card.changing);
            worker.writes = [];
            // Opened again, it reads what is true now.
            card.requested = true;
            answerRead(card, reply());
            compare(part(card, "pointerLeftHanded").current, false);
            // What became of the change that was left behind is still said.
            compare(part(card, "pointerSettingsMessage").text, "원래 설정으로 되돌렸어요.");

            // Left before the helper asked: the answer is already waiting for it.
            press(part(card, "pointerTapToClick"));
            card.requested = false;
            compare(worker.writes, ["REVERT\n"]);
            says(card, line("pending", {values: values({tap_to_click: false}), seconds: 10, guard: ["tap_to_click"]}));
            verify(!card.deciding, "a question nobody can see is not shown");
            compare(worker.writes, ["REVERT\n"]);
            says(card, line("reverted", {cause: "requested", revision: revision}));
            ends(card, 0);
            tryVerify(() => !card.changing);
            worker.writes = [];
        }

        function test_a_failure_is_said_and_the_file_is_read_again() {
            const card = shownCard();
            const row = part(card, "pointerNaturalScroll");
            press(row);
            compare(row.current, false);
            says(card, '{"ok": false, "event": "failed", "error": "conflict"}');
            const text = part(card, "pointerSettingsMessage").text;
            verify(text.startsWith("그 사이 설정 파일이 바뀌어서"), text);
            ends(card, 1);
            tryVerify(() => !card.changing);
            compare(row.current, true, "what was asked for is no longer shown as true");
            answerRead(card, reply({values: values({accel_speed: -0.5}), revision: next}));
            fuzzyCompare(part(card, "pointerSpeed").value, -0.5, 0.0001);
            compare(part(card, "pointerSettingsMessage").text, text, "the reason stays readable");
            compare(card.known.revision, next);
        }

        function test_a_helper_that_ends_without_a_word_is_a_failure() {
            const card = shownCard();
            press(part(card, "pointerNaturalScroll"));
            ends(card, 1);
            // Its last line may still be on the way.
            verify(card.changing);
            verify(!part(card, "pointerSettingsMessage").visible);
            tryVerify(() => !card.changing, 3000);
            verify(part(card, "pointerSettingsMessage").text.startsWith("설정을 바꾸지 못했어요."));
            answerRead(card, reply());
            compare(part(card, "pointerNaturalScroll").current, true);

            // The same exit, with the line arriving just after it.
            press(part(card, "pointerNaturalScroll"));
            ends(card, 0);
            verify(card.changing);
            says(card, line("applied", {values: values({natural_scroll: false})}));
            verify(!card.changing, "the line settles it at once");
            compare(part(card, "pointerSettingsMessage").text, "바꿨어요.");
            compare(part(card, "pointerNaturalScroll").current, false);
            wait(600);
            verify(!part(card, "bridgeWorker").running, "nothing is read again after a reported change");
        }

        function test_lines_that_are_not_the_helpers_change_nothing() {
            const card = shownCard();
            press(part(card, "pointerLeftHanded"));
            for (const text of ["", "left_handed = true", "[]", '{"ok": true, "event": "kept"}',
                                line("pending", {seconds: 600, guard: ["left_handed"]}),
                                line("pending", {seconds: 10, guard: ["natural_scroll"]})]) {
                says(card, text);
                verify(card.changing && !card.deciding && !card.concluded, text);
                compare(card.known.revision, revision);
            }
            says(card, '{"ok": false, "event": "failed", "error": "busy"}');
            ends(card, 1);
            tryVerify(() => !card.changing);
            answerRead(card, reply());
        }

        function test_a_file_that_cannot_be_changed_here_says_why_data() {
            return [
                {tag: "layout", reply: {writable: false, reason: "unsupported-layout", revision: ""}, text: "설정 파일의 마우스·터치패드 부분이"},
                {tag: "safe mode", reply: {writable: false, reason: "safe-mode"}, text: "안전 모드에서는"},
                {tag: "linked file", reply: {writable: false, reason: "symlink"}, text: "설정 파일을 안전하게 바꿀 수 없는"},
                {tag: "refused by the compositor", reply: {accepted: false}, text: "지금 설정 파일에 컴포지터가 받아들이지 않는"},
            ];
        }
        function test_a_file_that_cannot_be_changed_here_says_why(data) {
            const card = shownCard(reply(data.reply));
            const blocked = part(card, "pointerSettingsBlocked");
            verify(blocked.visible);
            verify(blocked.text.startsWith(data.text), blocked.text);
            verify(part(card, "pointerTouchpadGroup").visible, "the values are still shown");
            for (const name of toggles) verify(!part(card, name).enabled, name);
            verify(!part(card, "pointerSpeed").enabled && !part(card, "pointerAccelProfile").enabled);
            const reset = part(card, "pointerReset");
            verify(!reset.enabled);
            compare(reset.disabledReason, blocked.text);
            verify(!card.change("tap_to_click", false, null) && !card.reset(null));
            part(card, "pointerSpeed").settled(0.5);
            part(card, "pointerAccelProfile").chosen("flat");
            verify(!card.changing && !part(card, "pointerWorker").running, "nothing is asked of the helper");
        }

        function test_reset_is_offered_only_while_something_differs() {
            const card = shownCard(reply({sources: written()}));
            const reset = part(card, "pointerReset");
            verify(reset.visible && !reset.enabled);
            compare(reset.disabledReason, "이미 기본값이에요.");
            verify(!part(card, "pointerSettingsUnset").visible, "every value is written down");
            verify(!card.reset(reset));

            card.requested = false;
            card.requested = true;
            answerRead(card, reply({values: values({left_handed: true, accel_speed: -0.4, accel_profile: "flat"}),
                                    sources: written()}));
            verify(reset.enabled);
            press(reset);
            compare(asked(card), ["reset", "--expected", revision, "--interactive"]);
            compare(part(card, "pointerLeftHanded").current, false, "the defaults are shown at once");
            fuzzyCompare(part(card, "pointerSpeed").value, 0, 0.0001);
            compare(part(card, "pointerAccelProfile").current, "adaptive");
            pending(card, {}, ["left_handed"]);
            press(part(card, "pointerKeep"));
            says(card, line("kept", {sources: written()}));
            ends(card, 0);
            tryVerify(() => !card.changing);
            verify(!reset.enabled, "nothing is left to reset");
            // Its button has nothing to do now; the keyboard stays next to it.
            tryVerify(() => part(card, "pointerLeftHanded").activeFocus, 2000, "focus stays in the card");
            part(card, "pointerWorker").writes = [];
        }

        function test_a_reply_that_cannot_be_read_guesses_nothing_data() {
            return [
                {tag: "error", reply: {ok: false, error: "no-config-home"}},
                {tag: "incomplete", reply: {ok: true, values: {tap_to_click: true}, sources: {}, revision: "missing",
                                             writable: true, reason: "", accepted: true}},
            ];
        }
        function test_a_reply_that_cannot_be_read_guesses_nothing(data) {
            const card = shownCard(data.reply);
            compare(card.known, null);
            verify(part(card, "pointerSettingsMessage").text.startsWith("설정을 읽지 못했어요."));
            verify(!part(card, "pointerSettingsWaiting").visible);
            verify(!part(card, "pointerTouchpadGroup").visible && !part(card, "pointerMouseGroup").visible);
            verify(!part(card, "pointerReset").visible);
            verify(!card.change("tap_to_click", false, null));
        }

        function test_every_control_is_large_enough_to_touch() {
            const card = shownCard();
            const bottom = item => item.mapToItem(root, 0, item.height).y;
            for (const name of toggles.concat(["pointerSpeedSlider", "pointerAccelProfile", "pointerReset"])) {
                const item = part(card, name);
                verify(item.width >= 48 && item.height >= 48, name + " " + item.width + "x" + item.height);
            }
            verify(bottom(part(card, "pointerReset")) <= root.height, "the whole card is inside the window");
            press(part(card, "pointerLeftHanded"));
            pending(card, {left_handed: true}, ["left_handed"]);
            for (const name of ["pointerRevert", "pointerKeep"]) {
                const item = part(card, name);
                // Under the controls, so bringing a button into view shows the question above it.
                // The question has only just appeared: its place is known once it is laid out.
                tryVerify(() => item.width >= 48 && item.height >= 48
                          && bottom(item) > bottom(part(card, "pointerReset")), 2000, name + " is below the controls");
                verify(bottom(item) <= root.height, name + " is inside the window");
            }
            keyClick(Qt.Key_Space);
            says(card, line("reverted", {cause: "requested", revision: revision}));
            ends(card, 0);
            tryVerify(() => !card.changing);
            part(card, "pointerWorker").writes = [];
        }
    }
}
