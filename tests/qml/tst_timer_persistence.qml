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

    function init() {
        countdown.cancel();
        config.pendingOptions = null;
        config.queuedOptions = null;
        config.settingsWritable = true;
        config.applyOptions(config.normalized({shellNotifications: true}));
        store.writeCount = 0;
        store.persistedText = "";
    }
    function cleanup() {
        countdown.cancel();
        config.pendingOptions = null;
        config.queuedOptions = null;
    }
    function finishBothWrites() {
        store.finishSave();
        // A queued snapshot whose text equals the saved file is acknowledged
        // by Config itself: native FileView never signals an identical write.
        tryVerify(() => store.writeCount === 2 || !config.optionsSaving);
        if (config.pendingOptions) store.finishSave();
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
    function test_failed_initial_write_keeps_the_previous_quiet_state() {
        countdown.startFocus();
        countdown.cancel();
        store.failSave();
        compare(config.doNotDisturb, false);
        compare(config.pendingOptions, null);
        compare(config.queuedOptions, null);
    }
}
