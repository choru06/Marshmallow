// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

// The mouse and touchpad card of the control center. Its helper is the
// Process stand-in here, so no file is read or written and no compositor is
// asked; the tests print what standalone/pointer_settings.py would print.
// The helper itself is tests/test_pointer_settings.py, how its lines are read
// and worded tests/test_pointer_settings_logic.js.
//
// Two helpers read for the card: `get` (the settings) and `devices` (the
// connected touchpads and mice). Until a test answers `devices` the card
// knows no device and is about every device, as it was before it could choose.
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
        readonly property string mouse: "Logitech USB Optical Mouse"
        readonly property string pad: "ELAN0001:00 04F3:3140 Touchpad"
        readonly property string everyDevice: "연결된 마우스와 터치패드에 모두 같이 적용돼요. 기기가 지원하지 않는 항목은 바뀌지 않아요."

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
        // The process of the `get` helper and of the `devices` helper.
        function reader(card) {
            const worker = findChild(part(card, "pointerReader"), "bridgeWorker");
            verify(worker, "the settings reader");
            return worker;
        }
        function lister(card) {
            const worker = findChild(part(card, "pointerDeviceLister"), "bridgeWorker");
            verify(worker, "the device lister");
            return worker;
        }
        // `get` printed `value` and ended. `device` is the one it was asked about, if any.
        function answerRead(card, value, device) {
            const worker = reader(card);
            tryVerify(() => worker.running, 2000, "a read is waiting");
            compare(worker.command, ["python3", "-B", "/fixture/pointer_settings.py", "get"]
                    .concat(device ? ["--device", device] : []));
            worker.stdout.text = JSON.stringify(value);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(value.ok ? 0 : 1, 0);
            tryVerify(() => !card.busy, 2000, "the read ended");
        }
        // What `get --device` and a change for one device print: the device and what it sets itself.
        function deviceReply(name, overrides, change) {
            return reply(Object.assign({device: name, overrides: overrides}, change || {}));
        }
        function deviceLine(kind, name, overrides, change) {
            return line(kind, Object.assign({device: name, overrides: overrides}, change || {}));
        }
        function padRow(change) {
            return Object.assign({name: pad, kind: "touchpad", configured: false,
                                  supports: ["natural_scroll", "tap_to_click", "disable_while_typing", "left_handed",
                                             "accel_speed", "accel_profile"]}, change || {});
        }
        function mouseRow(change) {
            return Object.assign({name: mouse, kind: "mouse", configured: false,
                                  supports: ["natural_scroll", "left_handed", "accel_speed", "accel_profile"]},
                                 change || {});
        }
        function list(rows, reason) { return {ok: true, devices: rows, reason: reason || ""}; }
        // `devices` printed `value` and ended. The card asks when it is shown and
        // every few seconds after that; a test that cannot wait asks now.
        function answerList(card, value) {
            const worker = lister(card);
            if (!worker.running) verify(card.refreshDevices(), "the list is asked for");
            verify(worker.running);
            compare(worker.command, ["python3", "-B", "/fixture/pointer_settings.py", "devices"]);
            worker.stdout.text = JSON.stringify(value);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !part(card, "pointerDeviceLister").running, 2000, "the list arrived");
        }
        // The button of one device in the list; "" is every device.
        function choice(card, name) {
            let index = 0;
            for (let i = 0; i < card.devices.length; ++i)
                if (card.devices[i].name === name) index = i + 1;
            verify(name === "" || index > 0, name + " is listed");
            return part(card, "pointerDeviceChoice" + index);
        }
        // A card that knows `rows` and shows the settings of the device `name`.
        function chosenCard(name, value, rows) {
            const card = shownCard();
            answerList(card, list(rows === undefined ? [padRow(), mouseRow()] : rows));
            tryVerify(() => part(card, "pointerDeviceChooser").visible, 2000, "the devices are offered");
            press(choice(card, name));
            compare(card.device, name);
            answerRead(card, value, name);
            return card;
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
        // `own` is {device, overrides} when the change is one device's.
        function pending(card, change, guard, own) {
            says(card, line("pending", Object.assign({values: values(change), seconds: 10, guard: guard}, own || {})));
            verify(card.deciding, "the change waits for an answer");
            verify(part(card, "pointerDecision").visible);
            // The safe answer is the one under Enter and Space.
            tryVerify(() => part(card, "pointerRevert").activeFocus, 2000, "focus is on the safe answer");
        }

        function test_reads_once_it_is_shown_and_shows_what_the_file_says() {
            const card = createTemporaryObject(cardComponent, root, {});
            verify(card);
            wait(0);
            verify(!reader(card).running, "a closed card asks nothing");
            verify(!lister(card).running, "nor which devices there are");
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
            verify(!reader(card).running, "a reported change is not read again");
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
            verify(!reader(card).running, "nothing is read again after a reported change");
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

        function test_devices_are_offered_only_when_the_list_is_known() {
            const card = shownCard();
            const chooser = part(card, "pointerDeviceChooser");
            // Asked together with the settings; the settings do not wait for it.
            verify(lister(card).running);
            compare(lister(card).command, ["python3", "-B", "/fixture/pointer_settings.py", "devices"]);
            const poll = part(card, "pointerDevicePoll");
            verify(poll.running && poll.repeat && poll.interval >= 2000, "asked again while the card is open");
            verify(!chooser.visible && !part(card, "pointerDeviceHeading").visible, "nothing to choose yet");

            // No device, a compositor that cannot say, a line that is not the helper's: the card is as it was.
            for (const answer of [list([]), list([], "unsupported"), list([], "unavailable"), list([padRow()], "unavailable"),
                                  {ok: false, error: "process-exit"}, {ok: true, devices: "none", reason: ""},
                                  list([mouseRow({name: "*"})]), list([mouseRow({kind: "keyboard"})]),
                                  list([mouseRow(), mouseRow()])]) {
                answerList(card, answer);
                compare(card.devices.length, 0, JSON.stringify(answer));
                verify(!chooser.visible && !part(card, "pointerDeviceHeading").visible, JSON.stringify(answer));
            }
            compare(card.device, "");
            verify(part(card, "pointerTouchpadGestures").visible && part(card, "pointerReset").visible);
            verify(!part(card, "pointerClearDevice").visible);
            compare(part(card, "pointerTapToClick").note, "패드를 가볍게 두드려 클릭해요.");
            compare(part(card, "pointerSpeed").title, "포인터 속도");
            compare(part(card, "pointerSettingsScope").text, everyDevice);
            verify(!part(card, "pointerDeviceNotice").visible);
            verify(!reader(card).running && !card.changing, "the list alone reads and changes nothing");

            // A tick of the clock asks again.
            poll.triggered();
            verify(lister(card).running);
            answerList(card, list([padRow(), mouseRow()]));
            tryVerify(() => chooser.visible && part(card, "pointerDeviceHeading").visible, 2000, "the devices are offered");
            const names = ["pointerDeviceChoice0", "pointerDeviceChoice1", "pointerDeviceChoice2"];
            compare(names.map(name => part(card, name).text), ["모든 기기", "터치패드 · " + pad, "마우스 · " + mouse]);
            compare(names.map(name => part(card, name).Accessible.name), ["모든 기기", "터치패드, " + pad, "마우스, " + mouse]);
            compare(names.map(name => part(card, name).Accessible.role === Accessible.RadioButton), [true, true, true]);
            compare(names.map(name => part(card, name).Accessible.checked), [true, false, false]);
            verify(findChild(card, "pointerDeviceChoice3") === null);
            for (const name of names) {
                const item = part(card, name);
                tryVerify(() => item.width >= 48 && item.height >= 48, 2000, name + " is large enough to touch");
                verify(item.enabled, name);
            }
            // Every device is still what is shown, exactly as before.
            compare(card.device, "");
            verify(part(card, "pointerTouchpadGestures").visible && part(card, "pointerReset").visible);
            compare(part(card, "pointerSettingsScope").text, everyDevice);
            verify(!reader(card).running, "nothing is read again for the list");

            // The same list keeps its buttons; an answer that does not say keeps the list.
            const first = part(card, "pointerDeviceChoice1");
            answerList(card, list([padRow(), mouseRow()]));
            verify(part(card, "pointerDeviceChoice1") === first);
            answerList(card, list([], "unavailable"));
            compare(card.devices.length, 2);
            verify(chooser.visible);
            // A device with settings of its own is said where every device is set.
            answerList(card, list([padRow(), mouseRow({configured: true})]));
            verify(part(card, "pointerSettingsScope").text.startsWith(everyDevice));
            verify(part(card, "pointerSettingsScope").text.endsWith("따로 정해 둔 기기에는 그 기기의 설정이 먼저 적용돼요."));
            // The last one is unplugged.
            answerList(card, list([]));
            tryVerify(() => !chooser.visible && findChild(card, "pointerDeviceChoice0") === null, 2000,
                      "nothing is left to choose");
            compare(part(card, "pointerSettingsScope").text, everyDevice);

            // A closed card does not ask.
            card.requested = false;
            verify(!poll.running);
            verify(!card.refreshDevices());
        }

        function test_one_device_shows_its_own_settings_and_whose_the_rest_are() {
            const card = shownCard();
            answerList(card, list([padRow(), mouseRow()]));
            tryVerify(() => part(card, "pointerDeviceChooser").visible, 2000, "the devices are offered");
            press(choice(card, mouse));
            compare(card.device, mouse);
            compare(choice(card, mouse).Accessible.checked, true);
            compare(choice(card, "").Accessible.checked, false);
            // What is on screen is still every device's, and cannot be changed as such.
            compare(card.viewing, "");
            verify(part(card, "pointerTouchpadGestures").visible);
            verify(!part(card, "pointerNaturalScroll").enabled && !part(card, "pointerReset").enabled);
            verify(!card.change("natural_scroll", false, null) && !card.changing);
            answerRead(card, deviceReply(mouse, ["natural_scroll"], {values: values({natural_scroll: false})}), mouse);
            compare(card.viewing, mouse);

            // A mouse has no tap and nothing to switch off while typing; the gestures are no device's.
            for (const name of ["pointerTapToClick", "pointerDisableWhileTyping", "pointerTouchpadGestures"])
                verify(!part(card, name).visible, name);
            const scroll = part(card, "pointerNaturalScroll");
            verify(scroll.visible && scroll.enabled);
            compare(scroll.current, false);
            compare(scroll.note, "이 기기에만 따로 정했어요.");
            compare(scroll.divider, false, "the only row of its group");
            const hand = part(card, "pointerLeftHanded");
            verify(hand.visible && hand.enabled);
            compare(hand.current, false);
            compare(hand.note, "모든 기기 설정을 따라요.");
            compare(part(card, "pointerSpeed").title, "포인터 속도 · 모든 기기 설정을 따라요");
            compare(part(card, "pointerAccelProfileTitle").text, "빠르게 움직일 때 포인터가 가는 거리 · 모든 기기 설정을 따라요");
            verify(part(card, "pointerSpeed").enabled && part(card, "pointerAccelProfile").enabled);
            verify(!part(card, "pointerTouchpadHeading").visible && !part(card, "pointerMouseHeading").visible);
            verify(part(card, "pointerTouchpadGroup").visible && part(card, "pointerMouseGroup").visible);
            verify(!part(card, "pointerNothingOffered").visible);
            verify(!part(card, "pointerReset").visible, "defaults are for every device");
            const clear = part(card, "pointerClearDevice");
            verify(clear.visible && clear.enabled);
            compare(clear.text, "이 기기 설정 지우기");
            tryVerify(() => clear.width >= 48 && clear.height >= 48 && scroll.height >= 48, 2000, "large enough to touch");
            verify(part(card, "pointerSettingsScope").text.startsWith("이 기기에만 적용돼요."));
            verify(!part(card, "pointerWorker").running, "looking changes nothing");

            // The touchpad sets nothing itself: every row is there and follows.
            press(choice(card, pad));
            answerRead(card, deviceReply(pad, []), pad);
            for (const name of ["pointerTapToClick", "pointerNaturalScroll", "pointerDisableWhileTyping", "pointerLeftHanded"]) {
                const row = part(card, name);
                verify(row.visible && row.enabled, name);
                compare(row.note, "모든 기기 설정을 따라요.", name);
            }
            compare(part(card, "pointerNaturalScroll").current, true);
            compare(part(card, "pointerDisableWhileTyping").divider, false, "the last row now that the gestures are not shown");
            verify(!part(card, "pointerTouchpadGestures").visible);
            verify(clear.visible && !clear.enabled, "nothing of its own to remove");
            compare(clear.disabledReason, "이 기기에 따로 정한 설정이 없어요.");
            verify(!card.clear(clear) && !card.changing);

            // Back to every device: the card is as it always was.
            press(choice(card, ""));
            answerRead(card, reply());
            compare(card.viewing, "");
            for (const name of toggles) verify(part(card, name).visible && part(card, name).enabled, name);
            compare(part(card, "pointerTapToClick").note, "패드를 가볍게 두드려 클릭해요.");
            compare(part(card, "pointerDisableWhileTyping").divider, true);
            compare(part(card, "pointerSpeed").title, "포인터 속도");
            compare(part(card, "pointerAccelProfileTitle").text, "빠르게 움직일 때 포인터가 가는 거리");
            verify(part(card, "pointerTouchpadHeading").visible && part(card, "pointerMouseHeading").visible);
            verify(part(card, "pointerReset").visible && !clear.visible);
            compare(part(card, "pointerSettingsScope").text, everyDevice);
        }

        function test_a_change_for_one_device_is_written_for_that_device() {
            const card = chosenCard(pad, deviceReply(pad, []));
            const row = part(card, "pointerNaturalScroll");
            const clear = part(card, "pointerClearDevice");
            press(row);
            compare(asked(card), ["set", '{"natural_scroll":false}', "--expected", revision, "--interactive", "--device", pad]);
            compare(row.current, false, "the switch does not wait for the helper");
            verify(!choice(card, "").enabled && !choice(card, mouse).enabled, "another device waits for this change");
            verify(!clear.enabled);
            compare(clear.disabledReason, "바꾸는 중이에요.");
            says(card, deviceLine("applied", pad, ["natural_scroll"], {values: values({natural_scroll: false})}));
            compare(card.known.revision, next);
            compare(row.note, "이 기기에만 따로 정했어요.");
            compare(part(card, "pointerSettingsMessage").text, "바꿨어요.");
            ends(card, 0);
            tryVerify(() => !card.changing);
            verify(clear.enabled && choice(card, "").enabled);
            wait(0);
            verify(!reader(card).running, "a reported change is not read again");

            // The value every device already has sets nothing apart; the gestures and
            // the defaults are not one device's.
            verify(!card.change("tap_to_click", true, null));
            verify(!card.change("touchpad_gestures", false, null));
            verify(!card.reset(null));
            verify(!card.changing);

            const speed = part(card, "pointerSpeed");
            speed.settled(0.3);
            compare(asked(card), ["set", '{"accel_speed":0.3}', "--expected", next, "--interactive", "--device", pad]);
            says(card, deviceLine("applied", pad, ["natural_scroll", "accel_speed"],
                                  {values: values({natural_scroll: false, accel_speed: 0.3}), revision: revision}));
            ends(card, 0);
            tryVerify(() => !card.changing);
            fuzzyCompare(speed.value, 0.3, 0.0001);
            compare(speed.title, "포인터 속도 · 이 기기에만 따로 정했어요");

            // Its own settings go; what it follows then is the helper's to say.
            press(clear);
            compare(asked(card), ["reset", "--expected", revision, "--interactive", "--device", pad]);
            compare(row.current, false);
            says(card, deviceLine("applied", pad, []));
            ends(card, 0);
            tryVerify(() => !card.changing);
            compare(row.current, true);
            compare(row.note, "모든 기기 설정을 따라요.");
            fuzzyCompare(speed.value, 0, 0.0001);
            compare(speed.title, "포인터 속도 · 모든 기기 설정을 따라요");
            verify(clear.visible && !clear.enabled);
            compare(part(card, "pointerSettingsMessage").text, "바꿨어요.");
            compare(part(card, "pointerWorker").writes, [], "nothing was asked, so nothing is answered");
        }

        function test_a_risky_change_for_one_device_is_asked_about_too() {
            const card = chosenCard(mouse, deviceReply(mouse, []));
            const row = part(card, "pointerLeftHanded");
            const worker = part(card, "pointerWorker");
            const clear = part(card, "pointerClearDevice");
            press(row);
            compare(asked(card), ["set", '{"left_handed":true}', "--expected", revision, "--interactive", "--device", mouse]);
            pending(card, {left_handed: true}, ["left_handed"], {device: mouse, overrides: ["left_handed"]});
            verify(part(card, "pointerDecisionText").text.startsWith("마우스 좌우 버튼을 바꿨어요."));
            compare(row.current, true, "the change is in effect while it waits");
            verify(!choice(card, pad).enabled, "the question is answered before another device is chosen");
            keyClick(Qt.Key_Space);
            compare(worker.writes, ["REVERT\n"]);
            says(card, deviceLine("reverted", mouse, [], {cause: "requested", revision: revision}));
            compare(part(card, "pointerSettingsMessage").text, "원래 설정으로 되돌렸어요.");
            ends(card, 0);
            tryVerify(() => !card.changing);
            compare(row.current, false);
            compare(row.note, "모든 기기 설정을 따라요.");
            tryVerify(() => row.activeFocus, 2000, "focus returned to the switch");
            worker.writes = [];

            press(row);
            pending(card, {left_handed: true}, ["left_handed"], {device: mouse, overrides: ["left_handed"]});
            press(part(card, "pointerKeep"));
            compare(worker.writes, ["KEEP\n"]);
            says(card, deviceLine("kept", mouse, ["left_handed"], {values: values({left_handed: true})}));
            ends(card, 0);
            tryVerify(() => !card.changing);
            compare(row.current, true);
            compare(row.note, "이 기기에만 따로 정했어요.");
            tryVerify(() => row.activeFocus, 2000, "focus returned to the switch");
            worker.writes = [];

            // Taking its own setting away swaps the buttons back: the same question.
            press(clear);
            compare(asked(card), ["reset", "--expected", next, "--interactive", "--device", mouse]);
            pending(card, {}, ["left_handed"], {device: mouse, overrides: []});
            compare(row.current, false);
            press(part(card, "pointerKeep"));
            says(card, deviceLine("kept", mouse, [], {revision: revision}));
            compare(part(card, "pointerSettingsMessage").text, "바꾼 설정을 유지했어요.");
            ends(card, 0);
            tryVerify(() => !card.changing);
            verify(clear.visible && !clear.enabled, "nothing is left to remove");
            // Its button has nothing to do now; the keyboard stays next to it.
            tryVerify(() => row.activeFocus, 2000, "focus stays in the card");
            worker.writes = [];
        }

        function test_lines_and_reads_about_another_device_are_not_used() {
            const card = chosenCard(mouse, deviceReply(mouse, []));
            press(part(card, "pointerNaturalScroll"));
            for (const text of [line("applied", {values: values({natural_scroll: false})}),
                                deviceLine("applied", pad, ["natural_scroll"], {values: values({natural_scroll: false})}),
                                line("applied", {device: mouse}), line("applied", {overrides: []}),
                                deviceLine("applied", mouse, ["touchpad_gestures"])]) {
                says(card, text);
                verify(card.changing && !card.concluded, text);
                compare(card.known.revision, revision);
            }
            says(card, deviceLine("applied", mouse, ["natural_scroll"], {values: values({natural_scroll: false})}));
            verify(card.concluded);
            ends(card, 0);
            tryVerify(() => !card.changing);

            // Every device: a line about one device is as little its own.
            press(choice(card, ""));
            answerRead(card, reply());
            press(part(card, "pointerNaturalScroll"));
            compare(asked(card), ["set", '{"natural_scroll":false}', "--expected", revision, "--interactive"]);
            says(card, deviceLine("applied", mouse, ["natural_scroll"], {values: values({natural_scroll: false})}));
            verify(card.changing && !card.concluded);
            says(card, line("applied", {values: values({natural_scroll: false})}));
            verify(card.concluded);
            ends(card, 0);
            tryVerify(() => !card.changing);

            // A read that answers for another device, or for every device, shows nothing.
            for (const answer of [deviceReply(mouse, []), reply()]) {
                press(choice(card, pad));
                answerRead(card, answer, pad);
                compare(card.known, null);
                verify(part(card, "pointerSettingsMessage").text.startsWith("설정을 읽지 못했어요."));
                verify(!part(card, "pointerTouchpadGroup").visible && !part(card, "pointerClearDevice").visible);
                // The list is still there to go back by.
                press(choice(card, ""));
                answerRead(card, reply());
                verify(!part(card, "pointerSettingsMessage").visible);
                verify(part(card, "pointerTouchpadGroup").visible);
            }
        }

        function test_choosing_again_during_a_read_reads_the_last_choice() {
            const card = shownCard();
            answerList(card, list([padRow(), mouseRow()]));
            tryVerify(() => part(card, "pointerDeviceChooser").visible, 2000, "the devices are offered");
            const worker = reader(card);
            press(choice(card, mouse));
            tryVerify(() => worker.running, 2000, "the mouse is read");
            compare(worker.command.slice(3), ["get", "--device", mouse]);
            press(choice(card, pad));
            compare(card.device, pad);
            compare(worker.command.slice(3), ["get", "--device", mouse], "the running read is left alone");
            // Its answer is about a device that is not chosen any more.
            worker.stdout.text = JSON.stringify(deviceReply(mouse, ["natural_scroll"], {values: values({natural_scroll: false})}));
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            answerRead(card, deviceReply(pad, ["tap_to_click"], {values: values({tap_to_click: false})}), pad);
            compare(card.viewing, pad);
            compare(part(card, "pointerNaturalScroll").current, true);
            compare(part(card, "pointerTapToClick").current, false);
            compare(part(card, "pointerTapToClick").note, "이 기기에만 따로 정했어요.");
        }

        function test_a_device_that_goes_away_gives_way_to_every_device() {
            const card = chosenCard(mouse, deviceReply(mouse, ["natural_scroll"], {values: values({natural_scroll: false})}));
            const notice = part(card, "pointerDeviceNotice");
            const scroll = part(card, "pointerNaturalScroll");
            verify(!notice.visible);
            compare(scroll.current, false);
            answerList(card, list([padRow()]));
            compare(card.device, "");
            verify(notice.visible);
            compare(notice.text, "고른 기기가 연결되어 있지 않아서 모든 기기 설정을 보여 드려요.");
            verify(!scroll.enabled, "its values are not changed as every device's");
            answerRead(card, reply());
            compare(card.viewing, "");
            compare(scroll.current, true);
            verify(scroll.enabled && part(card, "pointerTouchpadGestures").visible);
            verify(part(card, "pointerReset").visible && !part(card, "pointerClearDevice").visible);
            verify(part(card, "pointerDeviceChooser").visible);
            compare(choice(card, "").Accessible.checked, true);
            compare(part(card, "pointerDeviceChoice1").text, "터치패드 · " + pad);
            tryVerify(() => findChild(card, "pointerDeviceChoice2") === null, 2000, "the mouse is not offered any more");
            verify(notice.visible, "the reason stays readable");

            // Choosing takes the note away. Then the last device goes too.
            press(choice(card, pad));
            verify(!notice.visible);
            answerRead(card, deviceReply(pad, []), pad);
            answerList(card, list([]));
            compare(card.device, "");
            verify(notice.visible);
            tryVerify(() => !part(card, "pointerDeviceChooser").visible, 2000, "nothing is left to choose");
            answerRead(card, reply());
            verify(part(card, "pointerTouchpadGestures").visible && part(card, "pointerReset").visible);
            // Closing the card ends the note.
            card.requested = false;
            verify(!notice.visible);
        }

        function test_a_device_that_goes_away_during_a_change_is_left_after_it() {
            const card = chosenCard(mouse, deviceReply(mouse, []));
            const worker = part(card, "pointerWorker");
            press(part(card, "pointerLeftHanded"));
            pending(card, {left_handed: true}, ["left_handed"], {device: mouse, overrides: ["left_handed"]});
            answerList(card, list([padRow()]));
            compare(card.device, mouse, "the question is answered first");
            verify(card.deciding && !part(card, "pointerDeviceNotice").visible);
            verify(card.answer(false));
            compare(worker.writes, ["REVERT\n"]);
            says(card, deviceLine("reverted", mouse, [], {cause: "requested", revision: revision}));
            ends(card, 0);
            tryVerify(() => !card.changing);
            compare(card.device, "");
            verify(part(card, "pointerDeviceNotice").visible);
            answerRead(card, reply());
            compare(card.viewing, "");
            compare(part(card, "pointerLeftHanded").current, false);
            compare(part(card, "pointerSettingsMessage").text, "원래 설정으로 되돌렸어요.");
            worker.writes = [];
        }

        function test_a_failure_or_a_new_look_reads_the_chosen_device_again() {
            const card = chosenCard(pad, deviceReply(pad, []));
            const row = part(card, "pointerTapToClick");
            press(row);
            compare(row.current, false);
            says(card, '{"ok": false, "event": "failed", "error": "conflict"}');
            ends(card, 1);
            tryVerify(() => !card.changing);
            compare(row.current, true, "what was asked for is no longer shown as true");
            answerRead(card, deviceReply(pad, ["tap_to_click"], {values: values({tap_to_click: false}), revision: next}), pad);
            compare(row.current, false);
            compare(row.note, "이 기기에만 따로 정했어요.");
            verify(part(card, "pointerSettingsMessage").text.startsWith("그 사이 설정 파일이 바뀌어서"));
            compare(card.known.revision, next);

            // Closed and opened again: the same device and the list are read again.
            card.requested = false;
            card.requested = true;
            answerRead(card, deviceReply(pad, []), pad);
            compare(card.device, pad);
            compare(row.current, true);
            compare(row.note, "모든 기기 설정을 따라요.");
            verify(lister(card).running, "the list is asked for with it");
            answerList(card, list([padRow(), mouseRow()]));
            compare(card.device, pad);
            compare(choice(card, pad).Accessible.checked, true);
        }

        function test_a_device_that_cannot_be_set_here_says_why() {
            const card = chosenCard(mouse, deviceReply(mouse, [], {writable: false, reason: "unsupported-layout", revision: ""}));
            const blocked = part(card, "pointerSettingsBlocked");
            verify(blocked.visible);
            verify(blocked.text.startsWith("설정 파일에서 이 기기 부분이"), blocked.text);
            verify(part(card, "pointerMouseGroup").visible, "the values are still shown");
            verify(!part(card, "pointerNaturalScroll").enabled && !part(card, "pointerLeftHanded").enabled);
            const clear = part(card, "pointerClearDevice");
            verify(clear.visible && !clear.enabled);
            compare(clear.disabledReason, blocked.text);
            verify(!card.change("natural_scroll", false, null) && !card.clear(null));
            verify(!card.changing && !part(card, "pointerWorker").running, "nothing is asked of the helper");
            // Every device can still be set.
            press(choice(card, ""));
            answerRead(card, reply());
            verify(!blocked.visible);
            verify(part(card, "pointerNaturalScroll").enabled);

            // A device that takes none of the settings has no rows, and says so.
            answerList(card, list([padRow(), mouseRow({supports: []})]));
            press(choice(card, mouse));
            answerRead(card, deviceReply(mouse, []), mouse);
            verify(part(card, "pointerNothingOffered").visible);
            verify(!part(card, "pointerTouchpadGroup").visible && !part(card, "pointerMouseGroup").visible);
            verify(!part(card, "pointerSettingsUnset").visible, "no row is spoken for");
            verify(clear.visible && !clear.enabled);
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
