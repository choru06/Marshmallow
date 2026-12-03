// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell

// The REAL Config.qml against the in-memory FileView store: a settings file
// that cannot be read is never written over, and recovery is explicit.
Item {
    id: root
    width: 480
    height: 640

    Component { id: configFactory; Shell.Config {} }
    Component { id: timerFactory; Shell.TimerState { property int completions: 0; onCompleted: completions++ } }
    Component { id: memoState; QtObject { property var theme: null; property string page: "memo" } }
    Component { id: memoFactory; Shell.Memo { width: 300; height: 300 } }
    Component { id: cardFactory; Shell.AppearanceSettings { width: 460 } }

    TestCase {
        name: "SettingsRecovery"
        when: windowShown
        readonly property string path: "/test-config/marshmallow-touch.json"
        readonly property string precious: JSON.stringify({schemaVersion: 5, memo: "소중한 메모",
            tasks: [{id: "keep", text: "남길 할 일", done: false}], pinnedApps: ["firefox"], flavour: "Mint"})

        function init() {
            failOnWarning(/.?/);
            TestFileStore.reset();
        }
        function config(text) {
            if (text !== undefined) {
                const files = {};
                files[path] = text;
                TestFileStore.files = files;
            }
            const item = createTemporaryObject(configFactory, root);
            verify(item !== null);
            return item;
        }
        function rescueOf(theme) { return findChild(theme, "settingsRescue"); }
        function reply(theme, code, value) {
            const rescue = rescueOf(theme);
            rescue.stdout.text = JSON.stringify(value) + "\n";
            rescue.stdout.streamFinished();
            rescue.running = false;
            rescue.exited(code, 0);
            wait(0);
        }
        function verifyQuarantined(theme, problem, original) {
            compare(theme.settingsProblem, problem);
            compare(theme.settingsWritable, false);
            compare(theme.messageSticky, true, "the error stays until it is resolved");
            verify(theme.settingsMessage.indexOf("설정 파일 복구") >= 0, "the message names the way forward");
            // Every kind of write is refused: memo, a recent app, quiet mode, a task.
            compare(theme.setOption("memo", "새 메모"), false);
            compare(theme.setOption("recentApps", ["org.kde.kate"]), false);
            compare(theme.setOption("doNotDisturb", true), false);
            compare(theme.setOption("tasks", [{id: "x", text: "새 할 일", done: false}]), false);
            compare(TestFileStore.writes.length, 0, "nothing was written");
            if (original === undefined) verify(!Object.prototype.hasOwnProperty.call(TestFileStore.files, path) || TestFileStore.files[path] === "");
            else compare(TestFileStore.files[path], original, "the unreadable file is kept exactly as it was");
            // The helper is asked whether a last-good copy exists.
            compare(rescueOf(theme).command[4], "status");
        }

        function test_trailing_comma_is_quarantined() {
            const text = precious.slice(0, -1) + ",}";
            verifyQuarantined(config(text), "invalid", text);
        }
        function test_truncated_file_is_quarantined() {
            const text = precious.slice(0, 40);
            verifyQuarantined(config(text), "invalid", text);
        }
        function test_empty_file_is_damage_not_a_fresh_install() {
            verifyQuarantined(config(""), "empty", "");
            TestFileStore.reset();
            verifyQuarantined(config("  \n"), "empty", "  \n");
        }
        function test_wrong_top_level_types_are_quarantined() {
            for (const text of ["[1, 2]", "\"text\"", "null", "42"]) {
                TestFileStore.reset();
                verifyQuarantined(config(text), "invalid", text);
            }
        }
        function test_newer_and_unknown_versions_are_never_written_over() {
            const newer = JSON.stringify({schemaVersion: 6, memo: "미래"});
            verifyQuarantined(config(newer), "newer", newer);
            TestFileStore.reset();
            const odd = JSON.stringify({schemaVersion: "5", memo: "?"});
            verifyQuarantined(config(odd), "version", odd);
        }
        function test_unreadable_file_is_quarantined() {
            TestFileStore.files = {"/test-config/marshmallow-touch.json": precious};
            TestFileStore.failReads = true;
            const theme = config();
            TestFileStore.failReads = false;
            verifyQuarantined(theme, "unreadable", precious);
        }
        function test_missing_file_is_a_fresh_install() {
            const theme = config();
            compare(theme.settingsProblem, "");
            compare(theme.settingsWritable, true);
            compare(theme.settingsMessage, "");
            verify(theme.setOption("memo", "처음"));
            compare(JSON.parse(TestFileStore.files[path]).memo, "처음");
        }
        function test_valid_file_loads_and_refreshes_the_last_good_copy_after_saves() {
            const theme = config(precious);
            compare(theme.memo, "소중한 메모");
            compare(theme.settingsWritable, true);
            const backup = findChild(theme, "settingsBackupTimer");
            verify(backup.running, "a valid file is copied to the last-good backup soon after loading");
            backup.stop();
            verify(theme.setOption("memo", "바뀐 메모"));
            verify(backup.running, "and again after a successful save");
            backup.triggered();
            compare(rescueOf(theme).command[4], "backup");
            compare(rescueOf(theme).command[5], path);
            reply(theme, 0, {ok: true, path: path + ".last-good"});
            compare(theme.lastGoodAvailable, true);
            compare(theme.rescueBusy, false);
        }
        function test_start_fresh_moves_the_file_aside_first() {
            const text = "{\"memo\": \"반쯤";
            const theme = config(text);
            reply(theme, 0, {ok: true, lastGood: false, savedAt: "", broken: 0});
            compare(theme.lastGoodAvailable, false);
            compare(theme.restoreLastGood(), false, "no backup, nothing to restore");
            verify(theme.startFresh());
            compare(rescueOf(theme).command[4], "quarantine");
            // Until the helper confirms the copy, writing stays refused.
            compare(theme.setOption("memo", "새 메모"), false);
            compare(TestFileStore.writes.length, 0);
            reply(theme, 0, {ok: true, path: path + ".broken-20261203-101010"});
            compare(theme.settingsProblem, "");
            compare(theme.settingsWritable, true);
            compare(theme.messageSticky, false);
            verify(theme.settingsMessage.indexOf(".broken-20261203-101010") >= 0, "the message says where the copy is");
            verify(theme.setOption("memo", "새 메모"));
            compare(JSON.parse(TestFileStore.files[path]).memo, "새 메모");
        }
        function test_failed_move_keeps_everything_refused() {
            const theme = config("{oops");
            reply(theme, 0, {ok: true, lastGood: false});
            verify(theme.startFresh());
            reply(theme, 1, {ok: false, error: "Permission denied"});
            compare(theme.settingsWritable, false);
            compare(theme.settingsProblem, "invalid");
            compare(theme.messageSticky, true);
            compare(theme.setOption("memo", "x"), false);
            compare(TestFileStore.files[path], "{oops");
        }
        function test_helper_that_never_answers_does_not_unlock_writes() {
            const theme = config("{oops");
            const rescue = rescueOf(theme);
            // No output at all: the result is drained after the exit, as a failure.
            rescue.running = false;
            rescue.exited(-1, 1);
            tryCompare(theme, "rescueBusy", false, 3000);
            compare(theme.lastGoodAvailable, false);
            verify(theme.startFresh());
            rescue.running = false;
            rescue.exited(1, 0);
            tryCompare(theme, "rescueBusy", false, 3000);
            compare(theme.settingsWritable, false);
            compare(TestFileStore.files[path], "{oops");
        }
        function test_restore_last_good_reloads_the_backup() {
            const theme = config("");
            reply(theme, 0, {ok: true, lastGood: true, savedAt: "2026-12-03 10:00", broken: 0});
            compare(theme.lastGoodAvailable, true);
            compare(theme.lastGoodSavedAt, "2026-12-03 10:00");
            verify(theme.restoreLastGood());
            compare(rescueOf(theme).command[4], "restore");
            // The helper moved the empty file aside and put the backup in place.
            const files = {};
            files[path] = precious;
            TestFileStore.files = files;
            reply(theme, 0, {ok: true, path: path + ".broken-1"});
            tryCompare(theme, "settingsWritable", true);
            compare(theme.settingsProblem, "");
            compare(theme.memo, "소중한 메모");
            compare(theme.tasks[0].text, "남길 할 일");
            compare(theme.flavour, "Mint");
            verify(theme.settingsMessage.indexOf("되살렸습니다") >= 0);
            verify(theme.setOption("memo", "이어서"));
            compare(JSON.parse(TestFileStore.files[path]).tasks[0].id, "keep");
        }
        function test_memo_says_it_cannot_save_and_keeps_text() {
            const theme = config("{oops");
            const state = createTemporaryObject(memoState, root, {theme: theme});
            const memo = createTemporaryObject(memoFactory, root, {stateModel: state});
            const note = findChild(memo, "memoText");
            const status = findChild(memo, "memoStatus");
            compare(note.readOnly, true, "nothing typed could be saved");
            verify(status.text.indexOf("저장할 수 없습니다") >= 0);
            compare(status.Accessible.role, Accessible.AlertMessage);
            memo.destroy();
            wait(0);
        }
        function test_failed_memo_write_shows_and_keeps_the_text() {
            const theme = config(precious);
            const state = createTemporaryObject(memoState, root, {theme: theme});
            let memo = createTemporaryObject(memoFactory, root, {stateModel: state});
            let note = findChild(memo, "memoText");
            TestFileStore.failWrites = true;
            note.text = "저장 안 될 메모";
            tryVerify(() => findChild(memo, "memoStatus").text.indexOf("저장하지 못했습니다") >= 0, 3000);
            compare(findChild(memo, "memoStatus").Accessible.role, Accessible.AlertMessage);
            compare(theme.memo, "소중한 메모");
            compare(theme.memoDraft, "저장 안 될 메모");
            // Closing keeps the text; reopening shows it again and saves it.
            TestFileStore.failWrites = true;
            memo.destroy();
            wait(0);
            tryCompare(theme, "savingSettings", false, 3000);
            compare(theme.memoDraft, "저장 안 될 메모", "the text is still kept after closing");
            TestFileStore.failWrites = false;
            memo = createTemporaryObject(memoFactory, root, {stateModel: state});
            note = findChild(memo, "memoText");
            compare(note.text, "저장 안 될 메모");
            tryCompare(theme, "memo", "저장 안 될 메모", 3000);
            compare(theme.memoDraft, null);
            memo.destroy();
            wait(0);
        }

        function test_recovery_card_offers_restore_and_a_confirmed_fresh_start() {
            const theme = config("{\"memo\": ");
            reply(theme, 0, {ok: true, lastGood: true, savedAt: "2026-12-02 21:40"});
            const page = createTemporaryObject(cardFactory, root, {theme: theme});
            const card = findChild(page, "settingsRecovery");
            verify(card.visible);
            const restore = findChild(card, "restoreLastGood");
            verify(restore.visible);
            const fresh = findChild(card, "startFresh");
            mouseClick(fresh);
            compare(theme.rescueBusy, false, "the first tap only asks for confirmation");
            mouseClick(fresh);
            compare(rescueOf(theme).command[4], "quarantine");
            reply(theme, 0, {ok: true, path: path + ".broken-x"});
            compare(card.visible, false);
            compare(card.implicitHeight, 0);
            page.destroy();
            wait(0);
        }

        // Focus timer and its quiet mode survive a restart or a crash.
        function startFocusAndCrash() {
            const theme = config(JSON.stringify({schemaVersion: 5, shellNotifications: true}));
            const timer = createTemporaryObject(timerFactory, root, {theme: theme});
            verify(timer.startFocus(25));
            compare(theme.doNotDisturb, true);
            const disk = JSON.parse(TestFileStore.files[path]);
            compare(disk.doNotDisturb, true);
            compare(disk.timerSession.quietOwned, true);
            // A crash: neither cancel() nor any teardown write happens.
            timer.destroy();
            theme.destroy();
            wait(0);
            return disk;
        }
        function test_restart_resumes_a_running_focus() {
            const disk = startFocusAndCrash();
            compare(JSON.parse(TestFileStore.files[path]).doNotDisturb, true, "teardown wrote nothing");
            const theme = config();
            const timer = createTemporaryObject(timerFactory, root, {theme: theme});
            compare(timer.running, true);
            compare(timer.focus, true);
            compare(timer.quietOwned, true);
            verify(timer.remaining > 25 * 60 - 5 && timer.remaining <= 25 * 60);
            timer.cancel();
            compare(theme.doNotDisturb, false, "quiet mode given back exactly once");
            compare(JSON.parse(TestFileStore.files[path]).timerSession, null);
            compare(disk.timerSession.focus, true);
        }
        function test_restart_after_the_focus_ended_completes_once_and_restores_quiet_mode() {
            startFocusAndCrash();
            const saved = JSON.parse(TestFileStore.files[path]);
            saved.timerSession.endsAt = Date.now() - 60000;
            const theme = config(JSON.stringify(saved));
            const timer = createTemporaryObject(timerFactory, root, {theme: theme});
            compare(timer.completions, 1, "the completion fires once, at start");
            compare(timer.finished, true);
            compare(timer.lastWasFocus, true);
            compare(theme.doNotDisturb, false);
            const disk = JSON.parse(TestFileStore.files[path]);
            compare(disk.doNotDisturb, false);
            compare(disk.timerSession, null);
            // A second start of the shell finds nothing to complete or restore.
            const again = createTemporaryObject(timerFactory, root, {theme: config()});
            compare(again.finished, false);
            compare(again.running, false);
            compare(again.completions, 0);
        }
        function test_user_quiet_mode_before_focus_is_never_taken_away() {
            const theme = config(JSON.stringify({schemaVersion: 5, shellNotifications: true, doNotDisturb: true}));
            const timer = createTemporaryObject(timerFactory, root, {theme: theme});
            timer.startFocus(1);
            compare(timer.quietOwned, false);
            timer.destroy();
            theme.destroy();
            wait(0);
            const saved = JSON.parse(TestFileStore.files[path]);
            saved.timerSession.endsAt = Date.now() - 1000;
            const next = config(JSON.stringify(saved));
            const restarted = createTemporaryObject(timerFactory, root, {theme: next});
            compare(restarted.finished, true);
            compare(next.doNotDisturb, true);
        }
        function test_paused_timer_resumes_paused() {
            const theme = config(JSON.stringify({schemaVersion: 5}));
            const timer = createTemporaryObject(timerFactory, root, {theme: theme});
            timer.start(10);
            timer.pause();
            timer.destroy();
            theme.destroy();
            wait(0);
            const restarted = createTemporaryObject(timerFactory, root, {theme: config()});
            compare(restarted.paused, true);
            compare(restarted.running, false);
            verify(restarted.remaining > 590 && restarted.remaining <= 600);
            restarted.resume();
            compare(restarted.running, true);
        }
    }
}
