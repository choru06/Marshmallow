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
    Component { id: presetFactory; Shell.PresetSettings { width: 300; backupOpen: true } }
    Component { id: islandFactory; Shell.IslandSettings { width: 460 } }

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
            compare(theme.settingsOrigin, "loaded");
            const backup = findChild(theme, "settingsBackupTimer");
            verify(!backup.running, "loading alone does not touch the last-good copy");
            verify(theme.setOption("memo", "바뀐 메모"));
            verify(backup.running, "a successful save of loaded settings schedules a refresh");
            backup.triggered();
            compare(rescueOf(theme).command[4], "backup");
            compare(rescueOf(theme).command[5], path);
            reply(theme, 0, {ok: true, path: path + ".last-good"});
            compare(theme.lastGoodAvailable, true);
            compare(theme.rescueBusy, false);
        }
        function test_manual_recovery_backup_uses_saved_file_and_reports_outcome() {
            const theme = config(precious);
            const page = createTemporaryObject(presetFactory, root, {theme:theme});
            verify(page !== null);
            const button = findChild(page,"createRecoveryBackup");
            const status = findChild(page,"manualBackupStatus");
            verify(button.visible);
            verify(button.enabled);
            verify(theme.createRecoveryBackup());
            compare(rescueOf(theme).command[4],"backup");
            compare(rescueOf(theme).command[5],path);
            verify(!button.enabled);
            verify(!theme.createRecoveryBackup());
            reply(theme,1,{ok:false,error:"space"});
            compare(theme.manualBackupState,"failed");
            verify(status.text.includes("확인하지 못했습니다"));
            verify(button.enabled);
            verify(theme.createRecoveryBackup());
            reply(theme,0,{ok:true,path:path+".last-good"});
            compare(theme.manualBackupState,"saved");
            verify(status.text.includes("만들었습니다"));
            compare(TestFileStore.writes.length,0);
            compare(TestFileStore.files[path],precious);
            theme.memoDraft = "미저장 메모";
            verify(!button.enabled);
            verify(status.text.includes("먼저 저장하세요"));
            verify(!theme.createRecoveryBackup());
            theme.memoDraft = null;
            verify(button.enabled);
            page.destroy();
            wait(0);
        }
        function test_manual_recovery_backup_preserves_existing_good_copy_on_fresh_start() {
            const theme = config("{}");
            verify(theme.createRecoveryBackup());
            compare(rescueOf(theme).command[4],"seed");
            reply(theme,0,{ok:true,path:path+".last-good",kept:true});
            compare(theme.manualBackupState,"kept");
            compare(TestFileStore.files[path],"{}");
            compare(TestFileStore.writes.length,0);
            theme.destroy();
            wait(0);
            const broken = config("{oops");
            verify(!broken.createRecoveryBackup());
            reply(broken,0,{ok:true,lastGood:true});
            verify(!broken.createRecoveryBackup());
            compare(broken.manualBackupState,"");
        }
        function test_defaults_never_replace_a_last_good_copy() {
            // No file (a fresh install), a file holding only defaults, and a
            // fresh start may create a missing copy but never replace one.
            for (const text of [undefined, "{}", JSON.stringify({schemaVersion: 5})]) {
                TestFileStore.reset();
                const theme = config(text);
                compare(theme.settingsOrigin, "fresh", String(text));
                verify(theme.setOption("recentApps", ["firefox"]));
                const backup = findChild(theme, "settingsBackupTimer");
                verify(backup.running);
                backup.triggered();
                compare(rescueOf(theme).command[4], "seed", String(text));
                reply(theme, 0, {ok: true, path: path + ".last-good", kept: true});
                compare(theme.lastGoodAvailable, false, "an existing copy was kept, not refreshed");
                backup.stop();
                theme.destroy();
                wait(0);
            }
            TestFileStore.reset();
            const broken = config("{\"memo\": \"반");
            reply(broken, 0, {ok: true, lastGood: true, savedAt: "2026-12-01 09:00"});
            verify(broken.startFresh());
            reply(broken, 0, {ok: true, path: path + ".broken-1", lastGood: path + ".broken-1.last-good"});
            compare(broken.settingsOrigin, "fresh");
            verify(broken.settingsMessage.indexOf(".broken-1.last-good") >= 0, "the message says where the old backup is");
            compare(broken.lastGoodAvailable, false, "the old copy was moved beside the broken file");
            verify(broken.setOption("memo", "새로"));
            findChild(broken, "settingsBackupTimer").triggered();
            compare(rescueOf(broken).command[4], "seed");
        }
        function test_failed_write_shows_a_persistent_plain_error() {
            const theme = config(precious);
            TestFileStore.failWrites = true;
            verify(theme.setOption("memo", "디스크가 가득"));
            tryCompare(theme, "savingSettings", false, 3000);
            compare(theme.messageSticky, true);
            verify(theme.settingsMessage.indexOf("저장하지 못했습니다") >= 0);
            verify(theme.settingsMessage.indexOf("저장 공간") >= 0, "a full disk is named, not only permissions");
            theme.dismissNotice();
            verify(theme.settingsMessage !== "", "closing a sheet does not hide it");
            compare(findChild(theme, "settingsBackupTimer").running, false, "a failed save schedules no backup");
            compare(TestFileStore.files[path], precious);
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
        function test_rescue_exit_owns_late_output_and_first_evidence() {
            const theme = config("{oops");
            const rescue = rescueOf(theme);
            const deadline = findChild(theme, "settingsRescueDeadline");
            rescue.running = false;
            rescue.exited(0, 0);
            deadline.triggered();
            verify(theme.rescueBusy);
            rescue.exited(1, 1);
            rescue.stdout.text = JSON.stringify({ok:true,lastGood:true});
            rescue.stdout.streamFinished();
            compare(theme.rescueStatus,"available");
            verify(!theme.settingsWritable);
            verify(theme.restoreLastGood());
            const files = {};
            files[path] = precious;
            TestFileStore.files = files;
            rescue.stdout.text = JSON.stringify({ok:true,path:path+".broken"});
            rescue.stdout.streamFinished();
            rescue.stdout.text = JSON.stringify({ok:false});
            rescue.stdout.streamFinished();
            rescue.running = false;
            rescue.exited(0, 0);
            tryCompare(theme,"settingsWritable",true);
            compare(theme.memo,"소중한 메모");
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
        function test_backup_probe_failure_is_not_no_backup_and_can_be_retried() {
            const theme = config("{oops");
            const page = createTemporaryObject(cardFactory, root, {theme: theme});
            const card = findChild(page, "settingsRecovery");
            const status = findChild(card, "settingsRecoveryStatus");
            const retry = findChild(card, "retryRecoveryStatus");
            compare(theme.rescueStatus, "checking");
            verify(!retry.enabled);
            verify(status.text.includes("확인 중"));
            reply(theme, 1, {ok:false,error:"offline"});
            compare(theme.rescueStatus, "failed");
            verify(status.text.includes("확인하지 못했습니다"));
            verify(retry.enabled);
            verify(!findChild(card,"restoreLastGood").visible);
            mouseClick(retry);
            compare(rescueOf(theme).command[4],"status");
            verify(!theme.refreshRescueStatus(),"duplicate probe rejected");
            reply(theme, 0, {ok:true,lastGood:false});
            compare(theme.rescueStatus,"unavailable");
            verify(status.text.includes("찾지 못했습니다"));
            mouseClick(retry);
            reply(theme, 0, {ok:true,lastGood:true,savedAt:"2026-12-05 10:00"});
            compare(theme.rescueStatus,"available");
            verify(findChild(card,"restoreLastGood").visible);
            verify(status.text.includes("2026-12-05 10:00"));
            compare(theme.settingsWritable,false);
            compare(TestFileStore.writes.length,0);
            compare(TestFileStore.files[path],"{oops");
            page.destroy();
            wait(0);
        }
        function test_restore_missing_reload_never_enables_settings_writes() {
            const theme = config("{oops");
            reply(theme,0,{ok:true,lastGood:true});
            verify(theme.restoreLastGood());
            TestFileStore.files = {};
            reply(theme,0,{ok:true,path:path+".broken-fixture"});
            tryCompare(theme,"rescueBusy",false);
            compare(theme.rescueStatus,"failed");
            verify(theme.settingsQuarantined);
            compare(theme.settingsWritable,false);
            verify(theme.settingsMessage.includes("다시 읽지 못했습니다"));
            compare(theme.setOption("memo","아직 저장하면 안 됨"),false);
            compare(TestFileStore.writes.length,0);
            verify(theme.refreshRescueStatus());
            reply(theme,0,{ok:true,lastGood:true});
            verify(theme.restoreLastGood());
            const files = {};
            files[path] = precious;
            TestFileStore.files = files;
            reply(theme,0,{ok:true,path:path+".broken-fixture"});
            tryCompare(theme,"settingsWritable",true);
            compare(theme.memo,"소중한 메모");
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
        function test_dark_mode_without_its_colours_says_so() {
            // This store holds no source/dark-palettes.json: the dark colours cannot be read.
            const theme = config(JSON.stringify({schemaVersion: 5, appearanceMode: "dark"}));
            compare(theme.darkPalettes, null);
            compare(theme.isDark, false);
            compare(theme.settingsMessage, theme.darkUnavailableMessage);
            verify(theme.setOption("appearanceMode", "light"));
            tryCompare(theme, "settingsMessage", "");
            verify(theme.setOption("appearanceMode", "dark"));
            tryCompare(theme, "settingsMessage", theme.darkUnavailableMessage);
            // A settings-file problem is not hidden by it.
            TestFileStore.reset();
            const broken = config("{");
            compare(broken.settingsProblem, "invalid");
            verify(broken.settingsMessage.indexOf("설정 파일 복구") >= 0);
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

        function test_memo_newer_text_survives_an_older_successful_write() {
            const theme = config(precious);
            const state = createTemporaryObject(memoState, root, {theme: theme});
            const memo = createTemporaryObject(memoFactory, root, {stateModel: state});
            const note = findChild(memo, "memoText");
            TestFileStore.deferWrites = true;
            note.text = "첫 초안";
            note.store(false);
            compare(theme.pendingOptions.memo, "첫 초안");
            note.text = "첫 초안과 새 내용";
            note.cursorPosition = 3;
            compare(theme.memoDraft, "첫 초안과 새 내용");
            TestFileStore.finishOne();
            compare(theme.memo, "첫 초안");
            compare(note.text, "첫 초안과 새 내용");
            compare(note.cursorPosition, 3);
            note.store(false);
            TestFileStore.finishOne();
            compare(theme.memo, "첫 초안과 새 내용");
            compare(theme.memoDraft, null);
            compare(findChild(memo, "memoStatus").text, "저장됨");
            compare(JSON.parse(TestFileStore.files[path]).memo, "첫 초안과 새 내용");
            TestFileStore.deferWrites = false;
            memo.destroy();
            wait(0);
        }

        function test_memo_newer_text_survives_an_older_failed_write_and_reopen() {
            const theme = config(precious);
            const state = createTemporaryObject(memoState, root, {theme: theme});
            let memo = createTemporaryObject(memoFactory, root, {stateModel: state});
            let note = findChild(memo, "memoText");
            TestFileStore.deferWrites = true;
            note.text = "첫 초안";
            note.store(false);
            note.text = "최신 초안";
            TestFileStore.failWrites = true;
            TestFileStore.finishOne();
            compare(theme.memo, "소중한 메모");
            compare(note.text, "최신 초안");
            compare(theme.memoDraft, "최신 초안");
            verify(findChild(memo, "memoStatus").text.includes("저장하지 못했습니다"));
            memo.destroy();
            wait(0);
            for (let i = 0; i < 5 && theme.optionsSaving; i++) {
                TestFileStore.finishOne();
                wait(0);
            }
            compare(theme.memoDraft, "최신 초안");
            TestFileStore.deferWrites = false;
            TestFileStore.failWrites = false;
            memo = createTemporaryObject(memoFactory, root, {stateModel: state});
            note = findChild(memo, "memoText");
            compare(note.text, "최신 초안");
            tryCompare(theme, "memo", "최신 초안", 3000);
            compare(theme.memoDraft, null);
            memo.destroy();
            wait(0);
        }

        function test_memo_can_return_to_saved_text_while_older_write_is_pending() {
            const theme = config(precious);
            const state = createTemporaryObject(memoState, root, {theme: theme});
            const memo = createTemporaryObject(memoFactory, root, {stateModel: state});
            const note = findChild(memo, "memoText");
            TestFileStore.deferWrites = true;
            note.text = "취소할 변경";
            note.store(false);
            note.text = "소중한 메모";
            compare(theme.memoDraft, "소중한 메모", "equal to disk is still a draft while the older write is pending");
            note.store(false);
            compare(theme.queuedOptions.memo, "소중한 메모");
            TestFileStore.finishOne();
            compare(note.text, "소중한 메모");
            tryVerify(() => theme.pendingOptions !== null);
            TestFileStore.finishOne();
            compare(theme.memo, "소중한 메모");
            compare(theme.memoDraft, null);
            compare(JSON.parse(TestFileStore.files[path]).memo, "소중한 메모");
            TestFileStore.deferWrites = false;
            memo.destroy();
            wait(0);
        }

        function test_unrelated_write_failure_does_not_report_a_memo_failure() {
            const theme = config(precious);
            const state = createTemporaryObject(memoState, root, {theme: theme});
            const memo = createTemporaryObject(memoFactory, root, {stateModel: state});
            const status = findChild(memo, "memoStatus");
            TestFileStore.deferWrites = true;
            verify(theme.setOption("flavour", "Lavender"));
            compare(status.text, "저장됨");
            TestFileStore.failWrites = true;
            TestFileStore.finishOne();
            compare(status.text, "저장됨");
            compare(theme.memoDraft, null);
            TestFileStore.failWrites = false;
            TestFileStore.deferWrites = false;
            memo.destroy();
            wait(0);
        }

        function test_memo_closed_before_its_write_fails_is_kept() {
            const theme = config(precious);
            const state = createTemporaryObject(memoState, root, {theme: theme});
            let memo = createTemporaryObject(memoFactory, root, {stateModel: state});
            // Another write is still on its way when the sheet closes, so the
            // closing save waits in the queue and fails after the page is gone.
            TestFileStore.deferWrites = true;
            verify(theme.setOption("recentApps", ["firefox"]));
            findChild(memo, "memoText").text = "닫자마자 실패";
            memo.destroy();
            wait(0);
            compare(theme.queuedOptions.memo, "닫자마자 실패");
            TestFileStore.failWrites = true;
            TestFileStore.finishOne();
            TestFileStore.deferWrites = false;
            tryCompare(theme, "savingSettings", false, 3000);
            compare(theme.memo, "소중한 메모");
            compare(theme.memoDraft, "닫자마자 실패", "the text is not silently lost");
            TestFileStore.failWrites = false;
            memo = createTemporaryObject(memoFactory, root, {stateModel: state});
            compare(findChild(memo, "memoText").text, "닫자마자 실패");
            tryCompare(theme, "memo", "닫자마자 실패", 3000);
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
        function test_restored_backup_resumes_its_focus_and_quiet_mode() {
            const running = JSON.parse(precious);
            running.shellNotifications = true;
            running.doNotDisturb = true;
            running.timerSession = {endsAt: Date.now() + 10 * 60000, total: 1500, paused: false, pausedMilliseconds: 0,
                                    focus: true, quietOwned: true, quietBefore: false};
            const damaged = JSON.stringify(running).slice(0, -1) + ",}";
            const theme = config(damaged);
            const timer = createTemporaryObject(timerFactory, root, {theme: theme});
            compare(timer.running, false, "nothing is resumed from an unreadable file");
            reply(theme, 0, {ok: true, lastGood: true, savedAt: "2026-12-03 10:00"});
            verify(theme.restoreLastGood());
            // The ended focus is completed, and its quiet mode given back once.
            running.timerSession.endsAt = Date.now() - 60000;
            const files = {};
            files[path] = JSON.stringify(running);
            TestFileStore.files = files;
            reply(theme, 0, {ok: true, path: path + ".broken-1"});
            tryCompare(theme, "settingsWritable", true);
            compare(timer.completions, 1);
            compare(theme.doNotDisturb, false, "quiet mode is never left on");
            const disk = JSON.parse(TestFileStore.files[path]);
            compare(disk.doNotDisturb, false);
            compare(disk.timerSession, null);
            compare(disk.memo, "소중한 메모");
        }
        function test_quiet_mode_left_by_a_crash_is_given_back_after_a_fresh_restart() {
            // Crash right after the focus started; the restart happens long after.
            startFocusAndCrash();
            const saved = JSON.parse(TestFileStore.files[path]);
            saved.timerSession.endsAt = Date.now() - 3600000;
            const theme = config(JSON.stringify(saved));
            compare(theme.doNotDisturb, true, "the file still says quiet");
            const timer = createTemporaryObject(timerFactory, root, {theme: theme});
            compare(timer.completions, 1);
            compare(theme.doNotDisturb, false);
            // Another TimerState (or a reload) does not complete or toggle again.
            const second = createTemporaryObject(timerFactory, root, {theme: theme});
            compare(second.completions, 0);
            compare(theme.doNotDisturb, false);
        }
        function test_quiet_mode_is_given_back_even_if_that_write_fails_once() {
            const theme = config(JSON.stringify({schemaVersion: 5, shellNotifications: true}));
            const timer = createTemporaryObject(timerFactory, root, {theme: theme});
            verify(timer.startFocus(25));
            compare(theme.doNotDisturb, true);
            // The focus ends while the disk refuses the write (full, read-only).
            TestFileStore.failWrites = true;
            timer.tick(timer.endsAt + 1000);
            compare(timer.completions, 1);
            tryCompare(theme, "savingSettings", false, 3000);
            compare(theme.doNotDisturb, true, "the failed write changed nothing");
            const retry = findChild(timer, "timerQuietRetry");
            verify(retry.running, "the shell tries again");
            TestFileStore.failWrites = false;
            retry.stop();
            retry.triggered();
            tryCompare(theme, "doNotDisturb", false, 3000);
            const disk = JSON.parse(TestFileStore.files[path]);
            compare(disk.doNotDisturb, false);
            compare(disk.timerSession, null);
            compare(timer.quietRestore, null);
            compare(timer.completions, 1, "the completion is not repeated");
        }
        function test_applied_preset_is_marked_with_a_check() {
            const theme = config(JSON.stringify({schemaVersion: 5}));
            const page = createTemporaryObject(presetFactory, root, {theme: theme});
            const mark = findChild(page, "presetCurrent_focus");
            verify(mark !== null);
            compare(mark.visible, false);
            verify(theme.applyPreset("focus"));
            tryCompare(mark, "visible", true, 3000);
            compare(findChild(page, "presetCurrent_soft").visible, false, "only the preset in effect");
            verify(findChild(page, "preset_focus").Accessible.description.indexOf("지금 적용됨") === 0);
            tryCompare(theme, "savingSettings", false, 3000);
            verify(theme.setOption("flavour", "Strawberry"));
            tryCompare(mark, "visible", false, 3000);
            page.destroy();
            wait(0);
        }
        function test_island_settings_reset_asks_twice_and_restores_defaults() {
            const theme = config(JSON.stringify({schemaVersion: 5, islandWidth: 440, islandSize: "large",
                islandShowMedia: false, mediaSeekStep: 30}));
            const page = createTemporaryObject(islandFactory, root, {theme: theme});
            const reset = findChild(page, "resetIslandSettings");
            verify(reset.enabled);
            verify(reset.height >= 48);
            mouseClick(reset);
            compare(page.confirmReset, true);
            compare(theme.editingOptions.islandWidth, 440, "the first tap only asks");
            verify(reset.text.indexOf("확인") >= 0);
            mouseClick(reset);
            tryCompare(theme.editingOptions, "islandWidth", 360, 3000);
            compare(theme.editingOptions.islandSize, "standard");
            compare(theme.editingOptions.islandShowMedia, true);
            compare(theme.editingOptions.mediaSeekStep, 10);
            tryCompare(reset, "enabled", false, 3000);
            compare(page.confirmReset, false);
            page.destroy();
            wait(0);
        }
        function test_island_choice_label_stacks_above_its_choices_when_narrow() {
            const theme = config(JSON.stringify({schemaVersion: 5}));
            const page = createTemporaryObject(islandFactory, root, {theme: theme, width: 320});
            wait(20);
            const row = findChild(page, "islandSizeRow");
            const label = findChild(page, "islandSizeLabel");
            const choice = findChild(page, "islandSizeChoice");
            compare(row.columns, 1);
            verify(choice.mapToItem(row, 0, 0).y >= label.mapToItem(row, 0, label.height).y - 0.5, "choices sit below the label");
            compare(choice.width, row.width, "choices keep the full width");
            page.width = 460;
            wait(20);
            compare(row.columns, 2);
            page.destroy();
            wait(0);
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
