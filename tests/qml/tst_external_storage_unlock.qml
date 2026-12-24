// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

// The passphrase form of a locked encrypted volume on its own. The daemon's
// helper is the Process stand-in: nothing is unlocked, and the tests print
// what `--helper unlock-external-storage` would print. The helper itself is
// checked in companion-shell/standalone/rust/tests/external_storage_process.rs.
Item {
    id: root
    width: 420
    height: 480
    EverydayTheme {
        id: sampleTheme
        property bool highContrast: false
        property bool reduceTransparency: false
        property string graphicsQuality: "balanced"
        property int glossStrength: 60
        property int textureStrength: 45
    }

    // QtTest types ASCII only; Korean is inserted where a test needs it.
    readonly property string secret: "correct horse 7"
    readonly property string unlockToken: "1".repeat(64)
    readonly property var lockedRow: ({device: "sdc1", label: "보관함", mounted: false, url: "", encrypted: true,
                                       locked: true, unlockToken: unlockToken})

    Shell.ExternalStorageUnlock {
        id: form
        width: 400
        theme: sampleTheme
        daemon: "/fixture/marshmallow-daemon"
    }
    SignalSpy { id: finished; target: form; signalName: "finished" }
    SignalSpy { id: closed; target: form; signalName: "closed" }

    TestCase {
        name: "ExternalStorageUnlock"
        when: windowShown

        function init() {
            form.close();
            form.daemon = "/fixture/marshmallow-daemon";
            form.blocked = false;
            const worker = part("externalUnlockWorker");
            worker.running = false;
            worker.writes = [];
            worker.command = [];
            worker.stdinEnabled = false;
            finished.clear();
            closed.clear();
            root.forceActiveFocus();
        }

        function part(name) {
            const item = findChild(form, name);
            verify(item, name);
            return item;
        }
        function field() { return part("externalUnlockPassphrase"); }
        function worker() { return part("externalUnlockWorker"); }
        function opened() {
            verify(form.open(root.lockedRow));
            tryVerify(() => field().activeFocus, 1000, "typing starts in the passphrase field");
            verify(form.visible);
        }
        function type(text) {
            for (const ch of text) keyClick(ch);
        }
        // The helper started, read its line and printed `reply`.
        function answer(reply) {
            const process = worker();
            process.stdout.text = JSON.stringify(reply);
            process.stdout.streamFinished();
            process.running = false;
            process.exited(reply.ok ? 0 : 1, 0);
        }
        function listing(mounted) {
            return {rows: [{device: "sdc1", label: "sdc1", mounted: false, url: "", encrypted: true, encryption: "luks",
                            locked: false, cleartextDevice: "dm_2d0", cleartextMounted: mounted, lockToken: "3".repeat(64)},
                           {device: "dm_2d0", label: "보관함", mounted: mounted, url: mounted ? "file:///run/media/u/x" : "",
                            encrypted: true, encryption: "luks", backingDevice: "sdc1"}],
                    truncated: false};
        }

        function test_the_field_is_masked_and_kept_from_suggestions() {
            opened();
            const input = field();
            compare(input.echoMode, TextInput.Password);
            verify(input.inputMethodHints & Qt.ImhSensitiveData);
            verify(input.inputMethodHints & Qt.ImhNoPredictiveText);
            verify(input.inputMethodHints & Qt.ImhHiddenText);
            compare(input.maximumLength, 512);
            type("abc");
            compare(input.text, "abc");
            verify(input.displayText !== "abc", "what is typed is not shown");
            compare(part("externalUnlockTitle").text, "‘보관함’ 잠금 해제");
            const submit = part("externalUnlockSubmit");
            verify(submit.width >= 48 && submit.height >= 48, "a touch target");
            verify(part("externalUnlockCancel").height >= 48);
        }

        function test_enter_sends_the_line_on_stdin_only_and_clears_the_field() {
            opened();
            type(root.secret);
            field().insert(field().text.length, " 비밀");
            keyClick(Qt.Key_Return);
            const process = worker();
            compare(field().text, "", "cleared before the helper even starts");
            verify(process.running);
            compare(process.command, ["/fixture/marshmallow-daemon", "--helper", "unlock-external-storage", "sdc1", root.unlockToken]);
            verify(JSON.stringify(process.command).indexOf("horse") < 0, "never in argv");
            verify(JSON.stringify(process.environment).indexOf("horse") < 0, "never in the environment");
            verify(process.stdinEnabled);
            compare(process.writes.length, 0, "nothing is written before the helper runs");
            process.started();
            compare(process.writes, [root.secret + " 비밀\n"]);
            verify(!process.stdinEnabled, "stdin is closed after the one line");
            compare(form.pending, "", "nothing of it is held after the write");
            verify(!part("externalUnlockSubmit").enabled && !part("externalUnlockCancel").enabled, "one request at a time");
            answer({ok: true, value: listing(true)});
            tryCompare(finished, "count", 1);
            const outcome = finished.signalArguments[0][0];
            compare(outcome.message, "잠금을 해제하고 연결했습니다.");
            compare(outcome.storage.rows.length, 1);
            compare(outcome.storage.rows[0].device, "dm_2d0");
            verify(!form.visible, "the form closes on success");
            compare(field().text, "");
        }

        function test_undo_never_brings_a_passphrase_back() {
            opened();
            type(root.secret);
            keyClick(Qt.Key_Return);
            field().undo();
            compare(field().text, "", "after submitting");
            worker().started();
            answer({ok: false, error: "storage-wrong-passphrase"}, 1);
            type(root.secret);
            field().selectAll();
            keyClick(Qt.Key_Backspace);
            form.close();
            opened();
            field().undo();
            compare(field().text, "", "after deleting it by hand and closing");
        }
        function test_a_wrong_passphrase_is_reported_once_and_never_retried() {
            opened();
            type("not it");
            keyClick(Qt.Key_Enter);
            worker().started();
            answer({ok: false, error: "storage-wrong-passphrase", message: "암호가 맞지 않습니다. 다시 입력하세요."});
            tryVerify(() => form.error !== "");
            compare(part("externalUnlockError").text, "암호가 맞지 않습니다. 확인한 뒤 다시 입력하세요.");
            verify(form.visible, "the user decides whether to try again");
            compare(finished.count, 0);
            compare(field().text, "");
            tryVerify(() => field().activeFocus);
            wait(50);
            verify(!worker().running, "no second attempt by itself");
            compare(worker().writes.length, 1);
            // Typing again clears the message; a second try is a second press.
            type("x");
            compare(form.error, "");
        }

        function test_cancelled_or_denied_authentication_is_explained() {
            opened();
            type(root.secret);
            keyClick(Qt.Key_Return);
            worker().started();
            answer({ok: false, error: "storage-auth-cancelled", message: "인증을 취소해 작업하지 않았습니다."});
            tryVerify(() => form.error.indexOf("인증을 취소했습니다") === 0);
            verify(form.visible);
            tryVerify(() => field().activeFocus, 1000, "the field takes focus back for a second, deliberate try");
            type(root.secret);
            keyClick(Qt.Key_Return);
            worker().started();
            answer({ok: false, error: "storage-not-authorized", message: "권한이 없어 작업하지 않았습니다."});
            tryCompare(finished, "count", 1);
            verify(finished.signalArguments[0][0].message.indexOf("권한이 없습니다") >= 0);
            verify(!form.visible, "nothing more to try here");
        }

        function test_nothing_is_sent_without_a_passphrase_or_the_daemon() {
            opened();
            keyClick(Qt.Key_Return);
            compare(form.error, "암호를 입력하세요.");
            verify(!worker().running);
            form.daemon = "";
            type(root.secret);
            keyClick(Qt.Key_Return);
            verify(!worker().running);
            compare(worker().writes.length, 0);
        }

        function test_escape_and_cancel_close_the_form_and_drop_the_text() {
            opened();
            type(root.secret);
            keyClick(Qt.Key_Escape);
            verify(!form.visible);
            compare(closed.count, 1);
            compare(field().text, "");
            verify(!worker().running);
            // Tab reaches the buttons, and Space on Cancel closes it too.
            opened();
            type("a");
            keyClick(Qt.Key_Tab);
            verify(part("externalUnlockCancel").activeFocus, "Cancel follows the field");
            keyClick(Qt.Key_Tab);
            verify(part("externalUnlockSubmit").activeFocus);
            keyClick(Qt.Key_Backtab);
            keyClick(Qt.Key_Space);
            tryVerify(() => !form.visible);
            compare(field().text, "");
            compare(closed.count, 2);
        }

        function test_a_late_reply_after_closing_is_ignored() {
            opened();
            type(root.secret);
            keyClick(Qt.Key_Return);
            worker().started();
            form.close();
            answer({ok: true, value: listing(true)});
            wait(50);
            compare(finished.count, 0);
            verify(!form.visible);
            verify(!form.open(Object.assign({}, root.lockedRow, {locked: false})), "only a locked row opens the form");
            form.blocked = true;
            verify(!form.open(root.lockedRow), "not while another storage request runs");
        }
    }
}
