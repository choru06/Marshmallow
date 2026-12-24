// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

// The keyboard accessibility card of the control center: sticky keys,
// bounce keys, slow keys and mouse keys. Its helper is the Process stand-in here, so no file is read or
// written and no compositor is asked; the tests print what
// standalone/keyboard_access_settings.py would print. The helper itself is
// tests/test_keyboard_access_settings.py, how its lines are read and worded
// tests/test_keyboard_access_logic.js.
Item {
    id: root
    width: 480
    height: 1240

    Shell.Config { id: config }
    Component {
        id: cardComponent
        Shell.KeyboardAccessCard {
            width: 420
            theme: config
            script: "/fixture/keyboard_access_settings.py"
        }
    }

    TestCase {
        id: test
        name: "KeyboardAccessCard"
        when: windowShown

        readonly property string revision: "ab".repeat(32)
        readonly property string next: "cd".repeat(32)
        readonly property var program: ["python3", "-B", "/fixture/keyboard_access_settings.py"]

        // A helper's exit is noticed on the next turn; let it finish first.
        function cleanup() { wait(0); }

        function part(owner, name) {
            const item = findChild(owner, name);
            verify(item, name);
            return item;
        }
        function readerOf(card) { return part(part(card, "keyboardAccessReader"), "bridgeWorker"); }
        function writerOf(card) { return part(part(card, "keyboardAccessWriter"), "bridgeWorker"); }
        function values(change) {
            return Object.assign({sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 0, mouse_keys: false,
                                  right_alt_hangul: false}, change || {});
        }
        // What a new install leaves: no key is written down.
        function sources(change) {
            return Object.assign({sticky_keys: "default", bounce_keys_ms: "default", slow_keys_ms: "default",
                                  mouse_keys: "default", right_alt_hangul: "default"}, change || {});
        }
        function written() {
            return {sticky_keys: "config", bounce_keys_ms: "config", slow_keys_ms: "config", mouse_keys: "config",
                    right_alt_hangul: "config"};
        }
        function reply(change) {
            return Object.assign({ok: true, values: values(), sources: sources(), revision: revision, writable: true,
                                  reason: "", accepted: true, path: "/test-config/marshmallow/compositor.toml"},
                                 change || {});
        }
        function applied(change) {
            return JSON.stringify(Object.assign({ok: true, event: "applied", values: values(), sources: written(),
                                                 revision: next, reload: "confirmed"}, change || {}));
        }
        // `get` printed `value` and ended.
        function answerRead(card, value) {
            const reader = readerOf(card);
            tryVerify(() => reader.running, 2000, "a read is waiting");
            compare(reader.command, program.concat(["get"]));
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
            if (card.known !== null)
                tryVerify(() => part(card, "keyboardAccessReset").y > 100, 2000, "the card is laid out");
            return card;
        }
        // The `set` or `reset` that is running, as the words after the script.
        function asked(card) {
            const writer = writerOf(card);
            tryVerify(() => card.changing && writer.running, 2000, "a change is running");
            compare(writer.command.slice(0, 3), program);
            verify(!readerOf(card).running, "nothing is read while a change runs");
            return writer.command.slice(3);
        }
        // The helper printed its one line and ended.
        function finish(card, text, code) {
            const writer = writerOf(card);
            writer.stdout.text = text;
            writer.stdout.streamFinished();
            writer.running = false;
            writer.exited(code, 0);
            tryVerify(() => !card.changing, 2000, "the change ended");
        }
        function press(item) {
            verify(item.visible && item.enabled, item.objectName + " can be pressed");
            item.forceActiveFocus(Qt.TabFocusReason);
            verify(item.activeFocus, item.objectName + " has focus");
            wait(20);
            keyClick(Qt.Key_Space);
        }
        function shownInterval(card) {
            const slider = part(card, "keyboardAccessBounceSlider");
            return part(card, "keyboardAccessBounce").valueLabel(slider.value);
        }

        function test_reads_once_it_is_shown_and_shows_what_the_file_says() {
            const card = createTemporaryObject(cardComponent, root, {});
            verify(card);
            wait(0);
            verify(!readerOf(card).running, "a closed card asks nothing");
            card.requested = true;
            verify(part(card, "keyboardAccessWaiting").visible);
            verify(!part(card, "keyboardAccessGroup").visible, "nothing is shown before it is known");
            verify(!part(card, "keyboardAccessReset").visible);
            answerRead(card, reply({values: values({sticky_keys: true, bounce_keys_ms: 300, slow_keys_ms: 450,
                                                    mouse_keys: true}),
                                    sources: written()}));

            verify(!part(card, "keyboardAccessWaiting").visible);
            verify(part(card, "keyboardAccessGroup").visible);
            const row = part(card, "keyboardAccessSticky");
            compare(row.text, "고정 키");
            compare(row.current, true);
            const slider = part(card, "keyboardAccessBounceSlider");
            tryVerify(() => Math.abs(slider.value - 300) < 0.001, 2000, "the interval of the file is shown");
            compare(shownInterval(card), "0.3초");
            const hold = part(card, "keyboardAccessSlowSlider");
            tryVerify(() => Math.abs(hold.value - 450) < 0.001, 2000, "the hold time of the file is shown");
            compare(part(card, "keyboardAccessSlow").valueLabel(hold.value), "0.45초");
            const mouse = part(card, "keyboardAccessMouse");
            compare(mouse.text, "마우스 키");
            compare(mouse.current, true);
            verify(row.enabled && part(card, "keyboardAccessBounce").enabled && mouse.enabled);
            verify(!part(card, "keyboardAccessBlocked").visible);
            verify(!part(card, "keyboardAccessMessage").visible);
            // What one, two and three presses do is said in plain words.
            const help = part(card, "keyboardAccessStickyHelp");
            verify(help.visible);
            for (const words of ["한 번 누를 때 다음 키 하나까지", "두 번 누르면 고정", "세 번째에 풀려요"])
                verify(help.text.indexOf(words) >= 0, words);
            verify(part(card, "keyboardAccessBounceHelp").visible);
            verify(!writerOf(card).running, "looking changes nothing");
        }

        function test_the_switch_is_asked_with_the_revision_and_shown_at_once() {
            const card = shownCard();
            const row = part(card, "keyboardAccessSticky");
            const bounce = part(card, "keyboardAccessBounce");
            const reset = part(card, "keyboardAccessReset");
            compare(row.current, false);
            mouseClick(row);
            compare(asked(card), ["set", '{"sticky_keys":true}', "--expected", revision]);
            compare(row.current, true, "the switch does not wait for the helper");
            verify(!row.enabled && !bounce.enabled && !reset.enabled, "nothing else changes meanwhile");
            compare(reset.disabledReason, "바꾸는 중이에요.");
            verify(!card.change("bounce_keys_ms", 300, null), "one change at a time");

            finish(card, applied({values: values({sticky_keys: true}), sources: sources({sticky_keys: "config"})}), 0);
            compare(card.known.revision, next);
            compare(card.known.sources.sticky_keys, "config");
            compare(part(card, "keyboardAccessMessage").text, "바꿨어요.");
            compare(row.current, true);
            verify(row.enabled && bounce.enabled && reset.enabled);
            wait(0);
            verify(!readerOf(card).running, "a reported change is not read again");

            // The next change is held against the file as it is now.
            press(row);
            compare(asked(card), ["set", '{"sticky_keys":false}', "--expected", next]);
            compare(row.current, false);
            finish(card, applied({revision: revision, reload: "unchanged"}), 0);
            compare(card.known.revision, revision);
            compare(part(card, "keyboardAccessMessage").text, "이미 그렇게 되어 있어요.");
            // The switch was unavailable for a moment; the keyboard is still on it.
            tryVerify(() => row.activeFocus, 2000, "focus returned to the switch");
            wait(0);
            verify(!readerOf(card).running);
        }

        function test_the_interval_is_set_in_steps_from_the_keyboard() {
            const card = shownCard();
            const bounce = part(card, "keyboardAccessBounce");
            const slider = part(card, "keyboardAccessBounceSlider");
            compare(bounce.title, "같은 키 다시 누름 무시");
            compare(slider.from, 0);
            compare(slider.to, 1000);
            compare(slider.stepSize, 50);
            compare(shownInterval(card), "끄기");

            slider.forceActiveFocus(Qt.TabFocusReason);
            verify(slider.activeFocus);
            wait(20);
            keyClick(Qt.Key_Right);
            compare(asked(card), ["set", '{"bounce_keys_ms":50}', "--expected", revision]);
            verify(!bounce.enabled);
            finish(card, applied({values: values({bounce_keys_ms: 50}), sources: sources({bounce_keys_ms: "config"})}), 0);
            tryVerify(() => Math.abs(slider.value - 50) < 0.001, 2000, "the thumb is on what is in effect");
            compare(shownInterval(card), "0.05초");
            compare(part(card, "keyboardAccessMessage").text, "바꿨어요.");
            // The next arrow key goes on from here.
            tryVerify(() => bounce.enabled && slider.activeFocus, 2000, "focus returned to the slider");

            // A pointer leaves the thumb somewhere; whole milliseconds are asked for.
            bounce.settled(300.4);
            compare(asked(card), ["set", '{"bounce_keys_ms":300}', "--expected", next]);
            finish(card, applied({values: values({bounce_keys_ms: 300}), sources: sources({bounce_keys_ms: "config"}),
                                  revision: revision}), 0);
            tryVerify(() => Math.abs(slider.value - 300) < 0.001, 2000);
            compare(shownInterval(card), "0.3초");

            // Where it already is asks nothing.
            bounce.settled(300);
            wait(0);
            verify(!card.changing && !writerOf(card).running);
        }

        function test_the_hold_time_of_slow_keys_has_a_slider_of_its_own() {
            const card = shownCard();
            const slow = part(card, "keyboardAccessSlow");
            const slider = part(card, "keyboardAccessSlowSlider");
            compare(slow.title, "길게 눌러야 입력");
            compare(slider.from, 0);
            compare(slider.to, 1000);
            compare(slider.stepSize, 50);
            compare(slow.valueLabel(slider.value), "끄기");
            verify(part(card, "keyboardAccessSlowHelp").text.startsWith("키를 정한 시간만큼"));

            slider.forceActiveFocus(Qt.TabFocusReason);
            verify(slider.activeFocus);
            wait(20);
            keyClick(Qt.Key_Right);
            compare(asked(card), ["set", '{"slow_keys_ms":50}', "--expected", revision]);
            verify(!slow.enabled);
            finish(card, applied({values: values({slow_keys_ms: 50}), sources: sources({slow_keys_ms: "config"})}), 0);
            tryVerify(() => Math.abs(slider.value - 50) < 0.001, 2000, "the thumb is on what is in effect");
            compare(slow.valueLabel(slider.value), "0.05초");
            compare(part(card, "keyboardAccessMessage").text, "바꿨어요.");
            tryVerify(() => slow.enabled && slider.activeFocus, 2000, "focus returned to the slider");
            verify(Math.abs(part(card, "keyboardAccessBounceSlider").value) < 0.001, "the other slider stayed");

            // A pointer leaves the thumb somewhere; whole milliseconds are asked for.
            slow.settled(300.4);
            compare(asked(card), ["set", '{"slow_keys_ms":300}', "--expected", next]);
            finish(card, applied({values: values({slow_keys_ms: 300}), sources: sources({slow_keys_ms: "config"}),
                                  revision: revision}), 0);
            tryVerify(() => Math.abs(slider.value - 300) < 0.001, 2000);
            compare(slow.valueLabel(slider.value), "0.3초");
            verify(part(card, "keyboardAccessReset").enabled, "it is not the default");

            // Longer than the slider usually goes, but allowed: the slider reaches it.
            card.requested = false;
            card.requested = true;
            answerRead(card, reply({values: values({slow_keys_ms: 1730}), sources: written()}));
            tryVerify(() => slider.to === 1750 && Math.abs(slider.value - 1730) < 0.001, 2000,
                      "1730 ms is not shown as one second");
            compare(slow.valueLabel(slider.value), "1.73초");

            // "기본값으로" turns it off with the others.
            press(part(card, "keyboardAccessReset"));
            compare(asked(card), ["reset", "--expected", revision]);
            finish(card, applied(), 0);
            tryVerify(() => slider.to === 1000 && Math.abs(slider.value) < 0.001, 2000);
            compare(slow.valueLabel(slider.value), "끄기");
        }

        function test_mouse_keys_have_a_switch_of_their_own() {
            const card = shownCard();
            const row = part(card, "keyboardAccessMouse");
            const sticky = part(card, "keyboardAccessSticky");
            const reset = part(card, "keyboardAccessReset");
            compare(row.current, false);
            verify(row.note.startsWith("숫자 키패드로"), row.note);
            // Which key does what is said in plain words.
            const help = part(card, "keyboardAccessMouseHelp");
            verify(help.visible);
            for (const words of ["숫자 대신 포인터를", "5는 클릭", "0은 누른 채", ".은 놓기"])
                verify(help.text.indexOf(words) >= 0, words);
            verify(!reset.enabled, "nothing to reset yet");

            mouseClick(row);
            compare(asked(card), ["set", '{"mouse_keys":true}', "--expected", revision]);
            compare(row.current, true, "the switch does not wait for the helper");
            compare(sticky.current, false, "the other switch is not touched");
            verify(!row.enabled && !sticky.enabled, "nothing else changes meanwhile");
            finish(card, applied({values: values({mouse_keys: true}), sources: sources({mouse_keys: "config"})}), 0);
            compare(card.known.values.mouse_keys, true);
            compare(card.known.sources.mouse_keys, "config");
            compare(part(card, "keyboardAccessMessage").text, "바꿨어요.");
            compare(row.current, true);
            verify(row.enabled && reset.enabled, "and it can be reset now");

            // Off again from the keyboard, held against the file as it is now.
            press(row);
            compare(asked(card), ["set", '{"mouse_keys":false}', "--expected", next]);
            compare(row.current, false);
            finish(card, applied({revision: revision}), 0);
            compare(card.known.values.mouse_keys, false);
            tryVerify(() => row.activeFocus, 2000, "focus returned to the switch");
            wait(0);
            verify(!readerOf(card).running, "a reported change is not read again");
        }

        function test_reset_switches_mouse_keys_off_with_the_rest() {
            const card = shownCard(reply({values: values({mouse_keys: true}), sources: sources({mouse_keys: "config"})}));
            const row = part(card, "keyboardAccessMouse");
            const reset = part(card, "keyboardAccessReset");
            compare(row.current, true);
            verify(reset.enabled, "mouse keys alone are something to reset");
            press(reset);
            compare(asked(card), ["reset", "--expected", revision]);
            compare(row.current, false, "the defaults are shown at once");
            finish(card, applied(), 0);
            compare(row.current, false);
            verify(!reset.enabled, "nothing is left to reset");
        }

        function test_mouse_keys_the_file_states_wrongly_are_said_on_their_row() {
            const card = shownCard(reply({sources: sources({mouse_keys: "invalid"})}));
            const note = part(card, "keyboardAccessMouse").note;
            verify(note.endsWith("파일에 적힌 값이 올바르지 않아요."), note);
            verify(part(card, "keyboardAccessSticky").note.indexOf("올바르지 않아요") < 0, "only the row it is about");
            verify(part(card, "keyboardAccessReset").enabled, "a wrong line can be put right");
        }

        function test_right_alt_becomes_the_hangul_key_with_a_switch_of_its_own() {
            const card = shownCard();
            const row = part(card, "keyboardAccessHangul");
            const mouse = part(card, "keyboardAccessMouse");
            const reset = part(card, "keyboardAccessReset");
            compare(row.text, "오른쪽 Alt를 한/영 키로 쓰기");
            compare(row.current, false);
            verify(row.note.startsWith("한/영 키를 눌러도"), row.note);
            // What it costs is said in plain words before it is switched on.
            const help = part(card, "keyboardAccessHangulHelp");
            verify(help.visible);
            for (const words of ["오른쪽 Alt가 한/영 키가 되어", "오른쪽 Alt는 Alt로 쓸 수 없고", "왼쪽 Alt는 그대로"])
                verify(help.text.indexOf(words) >= 0, words);
            verify(!reset.enabled, "nothing to reset yet");

            mouseClick(row);
            compare(asked(card), ["set", '{"right_alt_hangul":true}', "--expected", revision]);
            compare(row.current, true, "the switch does not wait for the helper");
            compare(mouse.current, false, "the other switches are not touched");
            verify(!row.enabled && !mouse.enabled, "nothing else changes meanwhile");
            finish(card, applied({values: values({right_alt_hangul: true}), sources: sources({right_alt_hangul: "config"})}), 0);
            compare(card.known.values.right_alt_hangul, true);
            compare(part(card, "keyboardAccessMessage").text, "바꿨어요.");
            verify(row.enabled && reset.enabled, "and it can be reset now");

            // Off again from the keyboard, held against the file as it is now.
            press(row);
            compare(asked(card), ["set", '{"right_alt_hangul":false}', "--expected", next]);
            compare(row.current, false);
            finish(card, applied({revision: revision}), 0);
            compare(card.known.values.right_alt_hangul, false);
            tryVerify(() => row.activeFocus, 2000, "focus returned to the switch");
        }

        function test_reset_switches_the_hangul_key_off_with_the_rest() {
            const card = shownCard(reply({values: values({right_alt_hangul: true}), sources: sources({right_alt_hangul: "config"})}));
            const row = part(card, "keyboardAccessHangul");
            const reset = part(card, "keyboardAccessReset");
            compare(row.current, true);
            verify(reset.enabled, "the switch alone is something to reset");
            press(reset);
            compare(asked(card), ["reset", "--expected", revision]);
            compare(row.current, false, "the defaults are shown at once");
            finish(card, applied(), 0);
            verify(!reset.enabled, "nothing is left to reset");
        }

        function test_a_keyboard_part_that_cannot_be_edited_closes_only_its_own_switch() {
            const card = shownCard(reply({sources: sources({right_alt_hangul: "unknown"})}));
            const row = part(card, "keyboardAccessHangul");
            const sticky = part(card, "keyboardAccessSticky");
            verify(!row.enabled, "this switch cannot be changed in such a file");
            verify(row.note.endsWith("파일에서 직접 바꿔 주세요."), row.note);
            verify(sticky.enabled && part(card, "keyboardAccessMouse").enabled, "the rest of the card works");
            verify(sticky.note.indexOf("바꿀 수 없는 형식") < 0, "only the row it is about");
            // The other switches still change, and the unknown one is not sent along.
            mouseClick(sticky);
            compare(asked(card), ["set", '{"sticky_keys":true}', "--expected", revision]);
            finish(card, applied({values: values({sticky_keys: true}),
                                  sources: sources({sticky_keys: "config", right_alt_hangul: "unknown"})}), 0);
            verify(!row.enabled && sticky.enabled);
            compare(row.current, false);
        }

        function test_a_hold_time_the_file_states_wrongly_is_said() {
            const card = shownCard(reply({sources: sources({slow_keys_ms: "invalid"})}));
            const help = part(card, "keyboardAccessSlowHelp").text;
            verify(help.endsWith("파일에 적힌 값이 올바르지 않아요."), help);
            verify(part(card, "keyboardAccessReset").enabled, "putting it right is offered");
        }

        function test_an_interval_between_the_steps_is_shown_as_it_is() {
            const card = shownCard(reply({values: values({bounce_keys_ms: 75}), sources: sources({bounce_keys_ms: "config"})}));
            const bounce = part(card, "keyboardAccessBounce");
            const slider = part(card, "keyboardAccessBounceSlider");
            tryVerify(() => Math.abs(slider.value - 75) < 0.001, 2000, "75 ms is not shown as 50 or 100");
            compare(shownInterval(card), "0.075초");
            compare(slider.to, 1000);
            verify(part(card, "keyboardAccessReset").enabled, "it is not the default");

            // From there the keyboard lands on a step again.
            slider.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            keyClick(Qt.Key_Right);
            compare(asked(card), ["set", '{"bounce_keys_ms":150}', "--expected", revision]);
            finish(card, applied({values: values({bounce_keys_ms: 150})}), 0);
            tryVerify(() => Math.abs(slider.value - 150) < 0.001, 2000);

            // Longer than the slider usually goes, but allowed: the slider reaches it.
            card.requested = false;
            card.requested = true;
            answerRead(card, reply({values: values({bounce_keys_ms: 1730}), sources: written()}));
            tryVerify(() => slider.to === 1750 && Math.abs(slider.value - 1730) < 0.001, 2000,
                      "1730 ms is not shown as one second");
            compare(shownInterval(card), "1.73초");
            verify(bounce.enabled);

            // Back at the default the slider is its usual length again.
            press(part(card, "keyboardAccessReset"));
            compare(asked(card), ["reset", "--expected", revision]);
            finish(card, applied(), 0);
            tryVerify(() => slider.to === 1000 && Math.abs(slider.value) < 0.001, 2000);
            compare(shownInterval(card), "끄기");
        }

        function test_a_failure_is_said_and_the_file_is_read_again() {
            const card = shownCard();
            const row = part(card, "keyboardAccessSticky");
            press(row);
            compare(asked(card), ["set", '{"sticky_keys":true}', "--expected", revision]);
            compare(row.current, true);
            finish(card, '{"ok": false, "event": "failed", "error": "conflict"}', 1);
            const text = part(card, "keyboardAccessMessage").text;
            verify(text.startsWith("그 사이 설정 파일이 바뀌어서"), text);
            compare(row.current, false, "what was asked for is no longer shown as true");
            answerRead(card, reply({values: values({bounce_keys_ms: 500}), sources: written(), revision: next}));
            tryVerify(() => Math.abs(part(card, "keyboardAccessBounceSlider").value - 500) < 0.001, 2000);
            compare(part(card, "keyboardAccessMessage").text, text, "the reason stays readable");
            compare(card.known.revision, next);
            // Unavailable twice, for the change and for the read; the keyboard is back on the switch.
            // The card hands the keyboard back on a later turn; a key pressed before that
            // is over would be let go of when the focus is taken up again.
            tryVerify(() => row.enabled && row.activeFocus && !card.focusBack, 2000, "focus returned to the switch");
            wait(20);

            // The same change again is asked against what was just read.
            keyClick(Qt.Key_Space);
            compare(asked(card), ["set", '{"sticky_keys":true}', "--expected", next]);
            finish(card, '{"ok": false, "event": "failed", "error": "config-rejected"}', 1);
            verify(part(card, "keyboardAccessMessage").text.startsWith("컴포지터가 바뀐 설정을 받아들이지 않아서"));
            answerRead(card, reply({revision: next}));
            compare(row.current, false);
        }

        function test_a_helper_that_ends_without_a_word_is_a_failure() {
            const card = shownCard();
            const row = part(card, "keyboardAccessSticky");
            const writer = writerOf(card);
            press(row);
            compare(asked(card), ["set", '{"sticky_keys":true}', "--expected", revision]);
            writer.running = false;
            writer.exited(1, 0);
            // Its line may still be on the way.
            verify(card.changing);
            verify(!part(card, "keyboardAccessMessage").visible);
            tryVerify(() => !card.changing, 3000);
            verify(part(card, "keyboardAccessMessage").text.startsWith("설정을 바꾸지 못했어요."));
            compare(row.current, false);
            answerRead(card, reply());

            // A line that is not the helper's is not believed either.
            press(row);
            compare(asked(card), ["set", '{"sticky_keys":true}', "--expected", revision]);
            finish(card, '{"ok": true, "event": "applied", "values": {"sticky_keys": true}}', 0);
            verify(part(card, "keyboardAccessMessage").text.startsWith("설정을 바꾸지 못했어요."));
            compare(card.known.revision, revision);
            compare(row.current, false, "nothing is taken from a line that cannot be read");
            answerRead(card, reply());
        }

        function test_a_helper_that_hangs_is_stopped_and_said() {
            const card = shownCard();
            const row = part(card, "keyboardAccessSticky");
            const writer = writerOf(card);
            writer.sentSignals = [];
            part(card, "keyboardAccessWriter").timeoutMs = 60;
            press(row);
            compare(asked(card), ["set", '{"sticky_keys":true}', "--expected", revision]);
            tryVerify(() => writer.sentSignals.length === 1, 2000, "it is stopped once");
            compare(writer.sentSignals, [9]);
            verify(card.changing, "until it is gone, nothing else is asked");
            writer.running = false;
            writer.exited(9, 1);
            tryVerify(() => !card.changing, 2000);
            verify(part(card, "keyboardAccessMessage").text.startsWith("너무 오래 걸려서"));
            compare(row.current, false);
            // What the file says now is read, not assumed.
            answerRead(card, reply({values: values({sticky_keys: true}), sources: written(), revision: next}));
            compare(row.current, true);
            writer.sentSignals = [];
        }

        function test_a_file_that_cannot_be_changed_here_says_why_data() {
            return [
                {tag: "layout", reply: {writable: false, reason: "unsupported-layout",
                                        sources: {sticky_keys: "unknown", bounce_keys_ms: "unknown",
                                                  slow_keys_ms: "unknown", mouse_keys: "unknown",
                                                  right_alt_hangul: "unknown"}},
                 text: "설정 파일의 접근성 부분이"},
                {tag: "safe mode", reply: {writable: false, reason: "safe-mode"}, text: "안전 모드에서는"},
                {tag: "linked file", reply: {writable: false, reason: "symlink"}, text: "설정 파일을 안전하게 바꿀 수 없는"},
                {tag: "unreadable", reply: {writable: false, reason: "unreadable", revision: ""}, text: "지금은 여기서 바꿀 수 없어요."},
                {tag: "refused by the compositor", reply: {accepted: false}, text: "지금 설정 파일에 컴포지터가 받아들이지 않는"},
            ];
        }
        function test_a_file_that_cannot_be_changed_here_says_why(data) {
            const card = shownCard(reply(data.reply));
            const blocked = part(card, "keyboardAccessBlocked");
            verify(blocked.visible);
            verify(blocked.text.startsWith(data.text), blocked.text);
            verify(part(card, "keyboardAccessGroup").visible, "the values are still shown");
            verify(!part(card, "keyboardAccessSticky").enabled && !part(card, "keyboardAccessBounce").enabled);
            verify(!part(card, "keyboardAccessMouse").enabled);
            const reset = part(card, "keyboardAccessReset");
            verify(!reset.enabled);
            compare(reset.disabledReason, blocked.text);
            verify(!card.change("sticky_keys", true, null) && !card.reset(null));
            part(card, "keyboardAccessBounce").settled(300);
            wait(0);
            verify(!card.changing && !writerOf(card).running, "nothing is asked of the helper");
        }

        function test_a_value_the_file_states_wrongly_is_said_on_its_row() {
            const card = shownCard(reply({sources: sources({sticky_keys: "invalid"}), accepted: false}));
            const note = part(card, "keyboardAccessSticky").note;
            verify(note.endsWith("파일에 적힌 값이 올바르지 않아요."), note);
            verify(part(card, "keyboardAccessBounceHelp").text.indexOf("올바르지 않아요") < 0, "only the row it is about");
            verify(part(card, "keyboardAccessBlocked").visible);
        }

        function test_reset_is_offered_only_while_something_differs() {
            const card = shownCard();
            const reset = part(card, "keyboardAccessReset");
            compare(reset.text, "기본값으로");
            verify(reset.visible && !reset.enabled);
            compare(reset.disabledReason, "이미 기본값이에요.");
            verify(!card.reset(reset));
            wait(0);
            verify(!writerOf(card).running);

            card.requested = false;
            card.requested = true;
            answerRead(card, reply({values: values({sticky_keys: true, bounce_keys_ms: 300}), sources: written()}));
            verify(reset.enabled);
            press(reset);
            compare(asked(card), ["reset", "--expected", revision]);
            const row = part(card, "keyboardAccessSticky");
            compare(row.current, false, "the defaults are shown at once");
            tryVerify(() => Math.abs(part(card, "keyboardAccessBounceSlider").value) < 0.001, 2000);
            finish(card, applied(), 0);
            compare(part(card, "keyboardAccessMessage").text, "바꿨어요.");
            compare(card.known.revision, next);
            verify(!reset.enabled, "nothing is left to reset");
            compare(reset.disabledReason, "이미 기본값이에요.");
            // Its button has nothing to do now; the keyboard stays next to it.
            tryVerify(() => row.activeFocus, 2000, "focus stays in the card");
        }

        function test_a_reply_that_cannot_be_read_guesses_nothing_data() {
            return [
                {tag: "error", reply: {ok: false, error: "no-config-home"}},
                {tag: "incomplete", reply: {ok: true, values: {sticky_keys: true}, sources: {}, revision: "missing",
                                             writable: true, reason: "", accepted: true}},
                {tag: "out of range", reply: {ok: true, values: values({bounce_keys_ms: 2001}), sources: written(),
                                               revision: "missing", writable: true, reason: "", accepted: true}},
                {tag: "wrong kind", reply: {ok: true, values: values({sticky_keys: 1}), sources: written(),
                                             revision: "missing", writable: true, reason: "", accepted: true}},
                {tag: "hold time out of range", reply: {ok: true, values: values({slow_keys_ms: 2001}),
                                                         sources: written(), revision: "missing", writable: true,
                                                         reason: "", accepted: true}},
                {tag: "written before slow keys", reply: {ok: true, values: {sticky_keys: false, bounce_keys_ms: 0},
                                                           sources: {sticky_keys: "config", bounce_keys_ms: "config"},
                                                           revision: "missing", writable: true, reason: "",
                                                           accepted: true}},
                {tag: "written before mouse keys",
                 reply: {ok: true, values: {sticky_keys: false, bounce_keys_ms: 0, slow_keys_ms: 0},
                         sources: {sticky_keys: "config", bounce_keys_ms: "config", slow_keys_ms: "config"},
                         revision: "missing", writable: true, reason: "", accepted: true}},
                {tag: "mouse keys of the wrong kind", reply: {ok: true, values: values({mouse_keys: 1}),
                                                               sources: written(), revision: "missing",
                                                               writable: true, reason: "", accepted: true}},
            ];
        }
        function test_a_reply_that_cannot_be_read_guesses_nothing(data) {
            const card = shownCard(data.reply);
            compare(card.known, null);
            verify(part(card, "keyboardAccessMessage").text.startsWith("설정을 읽지 못했어요."));
            verify(!part(card, "keyboardAccessWaiting").visible);
            verify(!part(card, "keyboardAccessGroup").visible);
            verify(!part(card, "keyboardAccessStickyHelp").visible && !part(card, "keyboardAccessBounceHelp").visible);
            verify(!part(card, "keyboardAccessReset").visible);
            verify(!card.change("sticky_keys", true, null) && !card.reset(null));
        }

        function test_it_reads_again_each_time_it_is_shown() {
            const card = shownCard();
            const row = part(card, "keyboardAccessSticky");
            mouseClick(row);
            compare(asked(card), ["set", '{"sticky_keys":true}', "--expected", revision]);
            finish(card, applied({values: values({sticky_keys: true})}), 0);
            verify(part(card, "keyboardAccessMessage").visible);

            card.requested = false;
            wait(0);
            verify(!readerOf(card).running && !writerOf(card).running, "a closed card asks nothing");
            verify(!part(card, "keyboardAccessMessage").visible, "an old result is not said again");
            // The file was edited by hand meanwhile.
            card.requested = true;
            answerRead(card, reply({values: values({bounce_keys_ms: 200}), sources: written(), revision: revision}));
            compare(row.current, false);
            tryVerify(() => Math.abs(part(card, "keyboardAccessBounceSlider").value - 200) < 0.001, 2000);
            compare(card.known.revision, revision);

            // Closed while a read is on its way: its answer is not shown to nobody,
            // and the next opening asks afresh.
            card.requested = false;
            card.requested = true;
            const reader = readerOf(card);
            tryVerify(() => reader.running, 2000);
            card.requested = false;
            reader.stdout.text = JSON.stringify(reply({values: values({sticky_keys: true}), revision: next}));
            reader.stdout.streamFinished();
            reader.running = false;
            reader.exited(0, 0);
            tryVerify(() => !card.busy, 2000);
            compare(card.known.revision, revision, "a read nobody waited for is not used");
            card.requested = true;
            answerRead(card, reply({values: values({sticky_keys: true}), sources: written(), revision: next}));
            compare(row.current, true);
            compare(card.known.revision, next);
        }

        function test_every_control_is_large_enough_to_touch() {
            const card = shownCard(reply({values: values({sticky_keys: true}), sources: written()}));
            const bottom = item => item.mapToItem(root, 0, item.height).y;
            for (const name of ["keyboardAccessSticky", "keyboardAccessBounceSlider", "keyboardAccessMouse",
                                "keyboardAccessHangul", "keyboardAccessReset"]) {
                const item = part(card, name);
                verify(item.width >= 48 && item.height >= 48, name + " " + item.width + "x" + item.height);
            }
            const reset = part(card, "keyboardAccessReset");
            compare(reset.label, "키보드 접근성 설정을 기본값으로");
            verify(bottom(reset) <= root.height, "the whole card is inside the window");
            tryVerify(() => bottom(part(card, "keyboardAccessBounceHelp")) <= reset.mapToItem(root, 0, 0).y, 2000,
                      "the explanation is above the button, not under it");
        }
    }
}
