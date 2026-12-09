// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

// Use the real Config queue, with FileView writes completed explicitly by tests.
TestCase {
    id: test
    name: "FocusTimerPersistence"
    when: windowShown
    Shell.Config { id: config }
    Shell.TimerState { id: countdown; theme: config }
    readonly property var store: findChild(config, "settingsStore")
    SignalSpy { id: earcons; target: countdown; signalName: "audibleCompleted" }

    function init() {
        countdown.cancel();
        config.pendingOptions = null;
        config.queuedOptions = null;
        config.settingsWritable = true;
        config.applyOptions(config.normalized({shellNotifications: true}));
        countdown.clearRetryState();
        store.writeCount = 0;
        store.persistedText = "";
        earcons.clear();
    }
    function cleanup() {
        countdown.cancel();
        config.pendingOptions = null;
        config.queuedOptions = null;
        countdown.clearRetryState();
    }
    function finishBothWrites() {
        const previousWrites = store.writeCount;
        store.finishSave();
        // A queued snapshot whose text equals the saved file is acknowledged
        // by Config itself: native FileView never signals an identical write.
        // The helper can also run after earlier start/pause/resume writes.
        tryVerify(() => store.writeCount > previousWrites || !config.optionsSaving);
        if (config.pendingOptions) store.finishSave();
        tryVerify(() => !config.optionsSaving);
    }
    function test_completion_sound_is_opt_in_and_emitted_once() {
        verify(countdown.startSeconds(1));
        countdown.tick(countdown.endsAt);
        compare(earcons.count, 0);
        finishBothWrites();
        countdown.cancel();
        finishBothWrites();
        config.applyOptions(config.normalized({shellNotifications:true,timerCompletionSound:true}));
        verify(countdown.startSeconds(1));
        const deadline = countdown.endsAt;
        countdown.tick(deadline);
        countdown.tick(deadline + 1);
        compare(earcons.count, 1);
        compare(earcons.signalArguments[0][0], "timer");
        finishBothWrites();
        countdown.cancel();
        finishBothWrites();
        verify(countdown.startBreak(1));
        countdown.tick(countdown.endsAt);
        compare(earcons.count, 2);
        compare(earcons.signalArguments[1][0], "break");
        finishBothWrites();
    }
    function test_expired_edit_does_not_touch_reentrant_replacement() {
        config.applyOptions(config.normalized({shellNotifications:true,timerCompletionSound:true}));
        const replace = () => countdown.start(3,false,false);
        countdown.completed.connect(replace);
        try {
            for (const action of ["pause","add","subtractMinute"]) {
                countdown.startFocus(5);
                finishBothWrites();
                countdown.endsAt = Date.now() - 1;
                countdown.lastTickAt = 0;
                countdown[action](1);
                verify(countdown.running && !countdown.paused);
                compare(countdown.total,180);
                verify(!countdown.focus);
                compare(config.currentOptions().timerSession.total,180);
                compare(earcons.signalArguments[earcons.count-1][0],"focus");
                finishBothWrites();
                countdown.cancel();
                finishBothWrites();
            }
        } finally { countdown.completed.disconnect(replace); }
    }
    function test_property_reentry_cannot_replace_a_timer_before_completion_commits() {
        config.applyOptions(config.normalized({shellNotifications:true,timerCompletionSound:true}));
        verify(countdown.startFocus(5));
        finishBothWrites();
        let attempted=false;
        let accepted=true;
        const replace=()=>{
            if (!attempted && countdown.remaining===0) {
                attempted=true;
                accepted=countdown.startBreak(3);
            }
        };
        countdown.remainingChanged.connect(replace);
        try {
            countdown.tick(countdown.endsAt);
            verify(attempted);
            verify(!accepted);
            verify(countdown.finished && !countdown.active);
            compare(countdown.total,300);
            compare(earcons.count,1);
            compare(earcons.signalArguments[0][0],"focus");
            finishBothWrites();
            compare(config.timerSession,null);
            verify(!config.doNotDisturb);
            verify(countdown.startBreak(3));
            compare(countdown.total,180);
            finishBothWrites();
        } finally { countdown.remainingChanged.disconnect(replace); }
    }
    function test_completion_sound_respects_quiet_late_and_restored_expiry() {
        config.applyOptions(config.normalized({shellNotifications:true,timerCompletionSound:true,doNotDisturb:true}));
        verify(countdown.startSeconds(1));
        countdown.tick(countdown.endsAt);
        compare(earcons.count, 0);
        finishBothWrites();
        countdown.cancel();
        finishBothWrites();
        config.applyOptions(config.normalized({shellNotifications:true,timerCompletionSound:true}));
        verify(countdown.startFocus(5));
        countdown.tick(countdown.endsAt);
        compare(earcons.count, 1);
        compare(earcons.signalArguments[0][0], "focus");
        finishBothWrites();
        countdown.cancel();
        finishBothWrites();
        verify(countdown.startSeconds(1));
        countdown.tick(countdown.endsAt + 5001);
        compare(earcons.count, 1);
        finishBothWrites();
        countdown.cancel();
        finishBothWrites();
        verify(countdown.startSeconds(1));
        countdown.tick(countdown.endsAt, true);
        compare(earcons.count, 1);
        finishBothWrites();
    }
    function test_custom_seconds_persist_pause_restore_and_complete() {
        for (const bad of [0, -1, 10801, 1.5, "30", null])
            verify(!countdown.startSeconds(bad));
        verify(!countdown.active);
        verify(countdown.startSeconds(30));
        store.finishSave();
        compare(config.timerSession.total, 30);
        compare(config.timerSession.focus, false);
        compare(config.doNotDisturb, false);
        countdown.pause();
        verify(countdown.paused);
        store.finishSave();
        const saved = config.timerSession;
        verify(saved.paused && saved.pausedMilliseconds > 0);
        compare(saved.total, 30);
        countdown.paused = false;
        countdown.pausedMilliseconds = 0;
        countdown.remaining = 0;
        countdown.total = 0;
        countdown.restored = false;
        countdown.restore();
        verify(countdown.paused);
        compare(countdown.total, 30);
        compare(countdown.pausedMilliseconds, saved.pausedMilliseconds);
        countdown.resume();
        store.finishSave();
        countdown.tick(countdown.endsAt);
        verify(countdown.finished);
        compare(countdown.kindLabel, "타이머 끝");
        store.finishSave();
        compare(config.timerSession, null);
        verify(!countdown.startSeconds(1), "acknowledge the completed timer first");
        countdown.cancel();
        verify(countdown.startSeconds(1));
        compare(countdown.total, 1);
    }
    function test_reset_paused_timer_preserves_focus_ownership_and_persistence() {
        countdown.startFocus(5);
        store.finishSave();
        countdown.tick(countdown.lastTickAt + 120000);
        countdown.pause();
        store.finishSave();
        // Make elapsed time deterministic even when pause corrects a mocked clock.
        countdown.pausedMilliseconds = 120000;
        countdown.remaining = 120;
        verify(countdown.canResetPaused);
        verify(countdown.resetPaused());
        verify(countdown.paused && !countdown.running && countdown.focus && countdown.quietOwned);
        compare(countdown.remaining,300);
        compare(countdown.progress,0);
        verify(!countdown.resetPaused());
        store.finishSave();
        compare(config.timerSession.pausedMilliseconds,300000);
        verify(config.timerSession.quietOwned && config.doNotDisturb);
        countdown.resume();
        store.finishSave();
        verify(!countdown.resetPaused());
        countdown.cancel();
        store.finishSave();
        verify(!config.doNotDisturb);
    }
    function test_subtract_minute_keeps_focus_and_persisted_paused_session() {
        countdown.startFocus(5);
        store.finishSave();
        const deadline = countdown.endsAt;
        verify(countdown.subtractMinute());
        compare(countdown.endsAt, deadline - 60000);
        compare(countdown.total, 240);
        verify(countdown.quietOwned);
        store.finishSave();
        compare(config.timerSession.total, 240);
        compare(config.timerSession.endsAt, deadline - 60000);
        verify(config.doNotDisturb);
        countdown.pause();
        store.finishSave();
        const left = countdown.pausedMilliseconds;
        verify(countdown.subtractMinute());
        compare(countdown.pausedMilliseconds, left - 60000);
        compare(countdown.total, 180);
        store.finishSave();
        compare(config.timerSession.pausedMilliseconds, left - 60000);
        verify(config.timerSession.quietOwned);
        countdown.pausedMilliseconds = 60000;
        countdown.remaining = 60;
        verify(!countdown.canSubtractMinute);
        verify(!countdown.subtractMinute());
        compare(countdown.total, 180);
        verify(countdown.paused && !countdown.finished);
        countdown.cancel();
        store.finishSave();
        verify(!config.doNotDisturb);
        verify(!countdown.subtractMinute());
    }
    function test_repeat_completed_plain_timer_keeps_duration_and_queued_session() {
        verify(!countdown.repeatCompleted());
        verify(countdown.startSeconds(30));
        store.finishSave();
        verify(!countdown.repeatCompleted());
        countdown.add(1);
        store.finishSave();
        compare(countdown.total, 90);
        countdown.pause();
        store.finishSave();
        verify(!countdown.repeatCompleted());
        countdown.resume();
        store.finishSave();
        countdown.tick(countdown.endsAt);
        verify(countdown.canRepeat);
        verify(!countdown.startSeconds(1));
        // Do not acknowledge the pending completion write first. Repeating
        // must leave the new session in the newest queued snapshot.
        verify(countdown.repeatCompleted());
        verify(!countdown.repeatCompleted());
        verify(countdown.running && !countdown.finished);
        compare(countdown.total, 90);
        compare(countdown.remaining, 90);
        compare(config.currentOptions().timerSession.total, 90);
        verify(!config.currentOptions().timerSession.focus);
        verify(!config.currentOptions().timerSession.rest);
        verify(!config.currentOptions().doNotDisturb);
        finishBothWrites();
        compare(config.timerSession.total, 90);
        verify(!config.doNotDisturb);
        countdown.cancel();
        store.finishSave();
        verify(!countdown.canRepeat);
    }
    function test_repeat_is_not_available_for_focus_or_break_completion() {
        for (const asFocus of [true, false]) {
            if (asFocus) countdown.startFocus(5);
            else countdown.startBreak(5);
            store.finishSave();
            countdown.tick(countdown.endsAt);
            verify(countdown.finished);
            verify(!countdown.canRepeat);
            verify(!countdown.repeatCompleted());
            store.finishSave();
            compare(config.timerSession, null);
            verify(!config.doNotDisturb);
        }
    }
    function test_immediate_cancel_restores_a_quiet_write_still_in_flight() {
        countdown.startFocus();
        compare(config.doNotDisturb, false, "first write has not committed");
        countdown.cancel();
        compare(config.currentOptions().doNotDisturb, false);
        finishBothWrites();
        compare(config.doNotDisturb, false);
        compare(JSON.parse(store.persistedText).doNotDisturb, false);
    }
    function test_replacing_focus_with_a_break_queues_the_restore() {
        countdown.startFocus();
        countdown.startBreak();
        compare(countdown.focus, false);
        compare(config.currentOptions().doNotDisturb, false);
        finishBothWrites();
        compare(config.doNotDisturb, false);
    }
    function test_a_break_is_named_as_a_break_until_it_ends() {
        countdown.startBreak(5);
        compare(countdown.rest, true);
        compare(countdown.focus, false);
        compare(countdown.kindLabel, "휴식");
        compare(countdown.session().rest, true, "a restarted shell still knows it is a break");
        countdown.tick(countdown.endsAt + 1000);
        compare(countdown.finished, true);
        compare(countdown.rest, false);
        compare(countdown.lastWasRest, true);
        compare(countdown.kindLabel, "휴식 끝");
        countdown.startFocus(25);
        compare(countdown.kindLabel, "집중");
        compare(countdown.lastWasRest, false);
        countdown.start(10, false);
        compare(countdown.rest, false, "a plain timer replaces the focus, not a break");
        compare(countdown.kindLabel, "타이머");
        countdown.tick(countdown.endsAt + 1000);
        compare(countdown.kindLabel, "타이머 끝");
        countdown.startFocus(25);
        countdown.tick(countdown.endsAt + 1000);
        compare(countdown.kindLabel, "집중 끝");
    }
    function test_pending_user_quiet_setting_is_not_owned_by_focus() {
        config.setOption("doNotDisturb", true);
        countdown.startFocus();
        compare(countdown.quietBefore, true);
        compare(countdown.quietOwned, false);
        countdown.cancel();
        store.finishSave();
        compare(config.doNotDisturb, true);
        compare(store.writeCount, 1);
    }
    function test_focus_uses_the_latest_pending_user_unmute() {
        config.doNotDisturb = true;
        config.setOption("doNotDisturb", false);
        countdown.startFocus();
        compare(countdown.quietBefore, false);
        compare(config.currentOptions().doNotDisturb, true);
        countdown.cancel();
        finishBothWrites();
        compare(config.doNotDisturb, false);
    }
    function test_manual_quiet_off_on_revokes_focus_ownership_in_one_snapshot() {
        countdown.startFocus();
        verify(countdown.quietOwned);
        verify(config.setOption("doNotDisturb", false));
        verify(!countdown.quietOwned);
        verify(config.setOption("doNotDisturb", true));
        verify(!config.currentOptions().timerSession.quietOwned);
        countdown.pause();
        verify(!config.currentOptions().timerSession.quietOwned);
        finishBothWrites();
        compare(config.doNotDisturb, true);
        compare(config.timerSession.quietOwned, false);
        countdown.resume();
        store.finishSave();
        countdown.tick(countdown.endsAt);
        store.finishSave();
        compare(config.timerSession, null);
        compare(config.doNotDisturb, true);
    }
    function test_manual_quiet_choice_survives_restart_and_cancel() {
        countdown.startFocus();
        store.finishSave();
        config.setOption("doNotDisturb", false);
        store.finishSave();
        config.setOption("doNotDisturb", true);
        store.finishSave();
        compare(config.timerSession.quietOwned, false);
        countdown.endsAt = 0;
        countdown.restored = false;
        countdown.restore();
        verify(countdown.running);
        verify(!countdown.quietOwned);
        countdown.cancel();
        store.finishSave();
        compare(config.doNotDisturb, true);
        compare(config.timerSession, null);
    }
    function test_running_clock_correction_persists_before_restart() {
        verify(countdown.startFocus(5));
        store.finishSave();
        const start = countdown.lastTickAt;
        const originalEnd = countdown.endsAt;
        const writes = store.writeCount;
        // Simulate two elapsed minutes, followed by a two-minute correction.
        countdown.tick(start + 120000);
        compare(countdown.remaining, 180);
        compare(store.writeCount, writes, "normal ticks must not save");
        countdown.tick(start);
        compare(countdown.remaining, 180);
        compare(countdown.endsAt, originalEnd - 120000);
        compare(config.currentOptions().timerSession.endsAt, countdown.endsAt);
        compare(store.writeCount, writes + 1);
        store.finishSave();
        const correctedEnd = countdown.endsAt;
        compare(JSON.parse(store.persistedText).timerSession.endsAt, correctedEnd);
        compare(config.timerSession.quietOwned, true);
        compare(config.doNotDisturb, true);
        countdown.endsAt = 0;
        countdown.restored = false;
        countdown.restore();
        compare(countdown.endsAt, correctedEnd, "restart must keep elapsed time");
        verify(countdown.remaining <= 180);
        verify(countdown.quietOwned);
        verify(config.doNotDisturb);
        compare(store.writeCount, writes + 1, "normal restore must not save again");
        countdown.tick(countdown.endsAt);
        store.finishSave();
        verify(countdown.finished);
        compare(config.timerSession, null);
        compare(config.doNotDisturb, false);
    }
    function test_restore_after_clock_moved_back_does_not_freeze_the_countdown() {
        verify(countdown.startFocus(25));
        store.finishSave();
        // The clock was set back an hour while the shell was away: the saved
        // end now lies further ahead than the whole focus lasts.
        const saved = JSON.parse(JSON.stringify(config.timerSession));
        saved.endsAt = Date.now() + 25 * 60 * 1000 + 60 * 60 * 1000;
        config.applyOptions(config.normalized({shellNotifications: true, doNotDisturb: true, timerSession: saved}));
        countdown.endsAt = 0;
        countdown.restored = false;
        countdown.restore();
        verify(countdown.running);
        // At most the full focus remains, and it keeps counting down.
        verify(countdown.endsAt <= Date.now() + 25 * 60 * 1000);
        const correctedEnd = countdown.endsAt;
        compare(config.currentOptions().timerSession.endsAt, correctedEnd);
        store.finishSave();
        compare(JSON.parse(store.persistedText).timerSession.endsAt, correctedEnd);
        countdown.tick(Date.now() + 60 * 1000);
        verify(countdown.remaining < 25 * 60, "remaining " + countdown.remaining);
    }
    function test_failed_manual_quiet_write_does_not_lose_persisted_claim() {
        countdown.startFocus();
        store.finishSave();
        config.setOption("doNotDisturb", false);
        verify(!countdown.quietOwned);
        store.failSave();
        tryVerify(() => !config.recoveringStore);
        verify(countdown.quietOwned);
        countdown.cancel();
        store.finishSave();
        compare(config.doNotDisturb, false);
        compare(config.timerSession, null);
    }
    function test_failed_manual_choice_and_queued_clear_retry_original_claim() {
        countdown.startFocus();
        store.finishSave();
        config.setOption("doNotDisturb", false);
        countdown.cancel();
        verify(!config.currentOptions().doNotDisturb);
        failClearAndRecover();
        countdown.retryClear();
        compare(config.currentOptions().doNotDisturb, false);
        store.finishSave();
        compare(config.doNotDisturb, false);
        compare(config.timerSession, null);
    }
    function test_manual_choice_after_failed_clear_is_not_overwritten_by_retry() {
        countdown.startFocus();
        store.finishSave();
        countdown.cancel();
        failClearAndRecover();
        config.setOption("doNotDisturb", true);
        store.finishSave();
        compare(config.timerSession.quietOwned, false);
        countdown.retryClear();
        store.finishSave();
        compare(config.doNotDisturb, true);
        compare(config.timerSession, null);
    }
    function test_restart_before_saves_finish_keeps_the_new_focus_quiet() {
        countdown.startFocus();
        countdown.cancel();
        countdown.startFocus();
        finishBothWrites();
        compare(config.doNotDisturb, true);
        countdown.cancel();
        store.finishSave();
        compare(config.doNotDisturb, false);
    }
    function test_restore_preserves_other_pending_customization() {
        countdown.startFocus();
        config.setOption("flavour", "Mint");
        countdown.cancel();
        finishBothWrites();
        compare(config.doNotDisturb, false);
        compare(config.flavour, "Mint");
    }
    function failClearAndRecover() {
        verify(config.pendingOptions !== null);
        store.failSave();
        tryVerify(() => !config.recoveringStore);
        verify(countdown.quietRetry.running, "a failed terminal write schedules a retry");
    }
    function test_cancelled_plain_timer_is_cleared_after_failed_save() {
        countdown.start(10, false);
        store.finishSave();
        verify(config.timerSession !== null);
        countdown.cancel();
        failClearAndRecover();
        countdown.retryClear();
        compare(config.currentOptions().timerSession, null);
        store.finishSave();
        compare(JSON.parse(store.persistedText).timerSession, null);
        compare(countdown.clearPending, false);
        compare(countdown.quietRetry.running, false);
    }
    function test_completed_focus_retries_session_and_quiet_restore_together() {
        countdown.startFocus();
        store.finishSave();
        compare(config.doNotDisturb, true);
        countdown.tick(countdown.endsAt + 1000);
        failClearAndRecover();
        countdown.retryClear();
        compare(config.currentOptions().doNotDisturb, false);
        compare(config.currentOptions().timerSession, null);
        store.finishSave();
        compare(config.doNotDisturb, false);
        compare(JSON.parse(store.persistedText).timerSession, null);
        compare(countdown.finished, true);
        compare(countdown.clearPending, false);
    }
    function test_new_timer_supersedes_failed_clear_retry() {
        countdown.start(10, false);
        store.finishSave();
        countdown.cancel();
        failClearAndRecover();
        countdown.start(20, false);
        compare(countdown.clearPending, false);
        compare(countdown.quietRetry.running, false);
        countdown.retryClear();
        store.finishSave();
        compare(JSON.parse(store.persistedText).timerSession.total, 1200);
        verify(countdown.running);
    }
    function test_new_session_restores_failed_focus_clear_data() {
        return [{tag: "timer", kind: "timer"}, {tag: "break", kind: "break"},
                {tag: "focus", kind: "focus"}, {tag: "manual", kind: "timer", manual: true}];
    }
    function test_new_session_restores_failed_focus_clear(data) {
        verify(countdown.startFocus(5));
        store.finishSave();
        verify(config.doNotDisturb);
        countdown.cancel();
        failClearAndRecover();
        verify(config.timerSession.focus && config.timerSession.quietOwned);
        verify(config.doNotDisturb);
        if (data.manual === true) {
            // An explicit choice revokes the old focus claim.
            verify(config.setOption("doNotDisturb", true));
            store.finishSave();
            verify(!config.timerSession.quietOwned);
        }
        if (data.kind === "focus") verify(countdown.startFocus(10));
        else if (data.kind === "break") verify(countdown.startBreak(10));
        else verify(countdown.startSeconds(600));
        const keepQuiet = data.kind === "focus" || data.manual === true;
        compare(config.currentOptions().doNotDisturb, keepQuiet);
        compare(config.currentOptions().timerSession.quietOwned, data.kind === "focus");
        compare(countdown.clearPending, false);
        compare(countdown.quietRetry.running, false);
        store.finishSave();
        compare(config.doNotDisturb, keepQuiet);
        compare(config.timerSession.total, 600);
        compare(config.timerSession.focus, data.kind === "focus");
        compare(config.timerSession.rest, data.kind === "break");
        countdown.cancel();
        store.finishSave();
        compare(config.timerSession, null);
        compare(config.doNotDisturb, data.manual === true);
    }
    function test_plain_timer_clear_preserves_manually_enabled_quiet() {
        config.setOption("doNotDisturb", true);
        store.finishSave();
        countdown.start(10, false);
        store.finishSave();
        countdown.cancel();
        failClearAndRecover();
        countdown.retryClear();
        store.finishSave();
        compare(config.doNotDisturb, true);
        compare(config.timerSession, null);
    }
    function test_failed_initial_write_keeps_the_previous_quiet_state() {
        countdown.startFocus();
        countdown.cancel();
        store.failSave();
        compare(config.doNotDisturb, false);
        compare(config.pendingOptions, null);
        compare(config.queuedOptions, null);
    }
}
