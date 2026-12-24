// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

// The shell's notification service with Quickshell's server replaced by a stand-in.
Item {
    id: root
    width: 200
    height: 200
    property int nextId: 1
    Component {
        id: centerComponent
        Shell.NotifyCenter {}
    }
    Component {
        id: noteComponent
        QtObject {
            id: note
            property int id: 0
            property var server: null
            property bool tracked: false
            property bool resident: false
            // QML reserves the identifier transient; expose its notify
            // signal on the double just as the real C++ QObject does.
            property bool transientValue: false
            signal transientChanged()
            onTransientValueChanged: transientChanged()
            // What the server and the centre hold: this object, or deliver()'s
            // view of it that also answers `transient`.
            property var face: note
            property int urgency: 1
            property string appName: "메신저"
            property string summary: "새 메시지 3개"
            property string body: ""
            property string image: ""
            property string appIcon: ""
            property string desktopEntry: ""
            property int expireTimeout: -1
            property var actions: []
            property int expireCalls: 0
            signal closed()
            function expire() { expireCalls++; closed(); if (server) server.untrack(face); }
            function dismiss() { closed(); if (server) server.untrack(face); }
        }
    }
    // Config's contract for the saved per-app popup list: a published
    // snapshot (editingOptions) and an explicit, possibly refused, write.
    Component {
        id: settingsComponent
        QtObject {
            property bool settingsLoaded: true
            property bool accept: true
            property int writes: 0
            property var editingOptions: ({notificationMutedApps: []})
            function setOption(key, value) {
                if (!accept) return false;
                writes++;
                const next = Object.assign({}, editingOptions);
                next[key] = value.slice();
                editingOptions = next;
                return true;
            }
        }
    }
    TestCase {
        name: "NotifyCenter"
        when: windowShown
        property var center: null
        property var server: null
        function init() {
            center = createTemporaryObject(centerComponent, root);
            verify(center !== null);
            server = findChild(center, "notificationServer");
            verify(server !== null);
        }
        function deliver(properties, defer) {
            const values = Object.assign({id: root.nextId++, server: server}, properties || {});
            // `transient` is a reserved word in QML source, so the double cannot
            // declare the property Quickshell's notification has. Answer it here.
            const transient = values.transient === true;
            delete values.transient;
            values.transientValue = transient;
            const made = createTemporaryObject(noteComponent, root, values);
            const note = !transient ? made : new Proxy(made, {
                get: (target, key) => {
                    if (key === "transient") return target.transientValue;
                    const value = target[key];
                    return typeof value === "function" && !value.connect ? value.bind(target) : value;
                },
                set: (target, key, value) => { target[key] = value; return true; }
            });
            made.face = note;
            server.notification(note);
            // The real server inserts a tracked object after notification
            // returns. Flush at the event boundary, not per property signal.
            if (note.tracked) server.track(note);
            if (!defer) center.flushNoteUpdates();
            return note;
        }
        function test_temporary_quiet_expiry_preserves_history_critical_and_manual_mode() {
            const ordinary = deliver();
            const urgent = deliver({urgency: 2});
            verify(center.startTemporaryQuiet());
            compare(center.temporaryQuietRemaining, 60);
            verify(center.effectiveQuiet);
            verify(!center.quiet);
            verify(!center.popups.includes(ordinary));
            verify(center.popups.includes(urgent));
            verify(center.list.includes(ordinary));
            const deadline = center.temporaryQuietUntil;
            verify(!center.startTemporaryQuiet());
            compare(center.temporaryQuietUntil, deadline);
            const suppressed = deliver();
            verify(!center.popups.includes(suppressed));
            verify(center.list.includes(suppressed));
            center.refreshTemporaryQuiet(deadline - 60000);
            compare(center.temporaryQuietRemaining, 1);
            center.quiet = true;
            center.refreshTemporaryQuiet(deadline);
            compare(center.temporaryQuietRemaining, 0);
            compare(center.temporaryQuietUntil, 0);
            verify(center.effectiveQuiet, "manual/focus quiet survives temporary expiry");
            center.quiet = false;
            verify(!center.effectiveQuiet);
            verify(!center.popups.includes(suppressed), "old popups are not replayed");
            const fresh = deliver();
            verify(center.popups.includes(fresh));
        }
        function test_temporary_quiet_cancel_and_expired_delivery() {
            center.quiet = true;
            verify(!center.startTemporaryQuiet());
            center.quiet = false;
            verify(center.startTemporaryQuiet());
            verify(center.stopTemporaryQuiet());
            verify(!center.stopTemporaryQuiet());
            verify(!center.effectiveQuiet);
            verify(center.startTemporaryQuiet());
            // Model a delayed timer/resume: delivery itself expires the period.
            center.temporaryQuietUntil = Date.now() - 1;
            const fresh = deliver();
            compare(center.temporaryQuietRemaining, 0);
            verify(!center.effectiveQuiet);
            verify(center.popups.includes(fresh));
        }
        function test_read_state_keeps_history_and_new_delivery_is_unread() {
            center.quiet = true;
            const first = deliver({appName:"메일"});
            const other = deliver({appName:"메신저"});
            compare(center.unreadCount, 2);
            const target = {key:String(first.id), app:"메일", note:first,
                revision:center.arrivalOrder[first.id], summary:first.summary, body:first.body, urgency:first.urgency};
            verify(center.markRead([target]));
            compare(center.unreadCount, 1);
            compare(center.count, 2);
            compare(first.expireCalls, 0);
            first.body = "새 내용";
            center.flushNoteUpdates();
            compare(center.unreadCount, 2);
            verify(!center.markRead([target]));
            other.dismiss();
            tryCompare(center, "unreadCount", 1);
            first.dismiss();
            tryCompare(center, "count", 0);
            center.pruneHistory();
            compare(Object.keys(center.readOrder).length, 0);
        }
        function test_mark_unread_does_not_represent_or_expire_notification() {
            const first=deliver({appName:"메일"});
            const second=deliver({appName:"메신저"});
            const target={key:String(first.id),app:"메일",note:first,revision:center.arrivalOrder[first.id],
                summary:first.summary,body:first.body,urgency:first.urgency};
            verify(center.markRead([target]));
            const before=center.popups.slice();
            const revision=center.arrivalOrder[first.id];
            const time=center.arrived[first.id];
            verify(center.markUnread([target]));
            compare(center.unreadCount,2);
            compare(center.count,2);
            compare(center.popups,before);
            compare(center.arrivalOrder[first.id],revision);
            compare(center.arrived[first.id],time);
            compare(first.expireCalls,0);
            verify(!center.markUnread([target]));
            verify(center.markRead([target]));
            first.body="새 내용";
            center.flushNoteUpdates();
            verify(!center.markUnread([target]));
        }
        function test_app_popup_mute_keeps_history_and_critical_alerts() {
            const mail=deliver({appName:"메일"});
            const other=deliver({appName:"메신저"});
            const transient=deliver({appName:"메일",transient:true});
            const critical=deliver({appName:"메일",urgency:2});
            verify(center.setAppMuted("메일",true));
            compare(center.popups.length,2);
            verify(center.popups.includes(critical));
            verify(center.popups.includes(other));
            verify(center.list.includes(mail));
            compare(transient.expireCalls,1);
            compare(center.unreadCount,3);
            const next=deliver({appName:"메일"});
            verify(!center.popups.includes(next));
            verify(center.list.includes(next));
            next.body="갱신";
            center.flushNoteUpdates();
            verify(!center.popups.includes(next));
            next.urgency=2;
            tryVerify(()=>center.popups.includes(next));
            next.urgency=1;
            tryVerify(()=>!center.popups.includes(next));
            center.clearAll();
            compare(center.count,0);
            compare(center.mutedApps.join(","),"메일");
            verify(center.setAppMuted("메일",false));
            compare(center.popups.length,0);
            const again=deliver({appName:"메일"});
            verify(center.popups.includes(again));
            verify(!center.setAppMuted("존재하지 않는 앱",true));
        }
        // C2: replaces_id updates the same object without a new signal.
        function test_replaced_notification_pops_up_again_and_refreshes_age() {
            const note = deliver();
            compare(center.popups.length, 1);
            center.dismissPopup(note);
            compare(center.popups.length, 0);
            const later = new Date(Date.now() + 10 * 60000);
            compare(center.age(note, later), "10분 전");
            note.summary = "새 메시지 5개";
            center.flushNoteUpdates();
            compare(center.popups.length, 1, "the update shows a popup again");
            verify(center.popups[0] === note);
            compare(center.age(note, new Date()), "방금", "the history entry has the new time");
        }
        function test_update_while_shown_keeps_the_single_card() {
            const first = deliver();
            const second = deliver({appName: "다운로드"});
            compare(center.popups.length, 2);
            verify(center.popups[0] === second);
            first.body = "50%";
            center.flushNoteUpdates();
            compare(center.popups.length, 2, "no duplicate card");
            verify(center.popups[0] === second, "a card already on screen keeps its place");
        }
        function test_enabling_quiet_retracts_ordinary_popups_without_losing_history() {
            const ordinary=deliver();
            const urgent=deliver({urgency:2});
            compare(center.popups.length,2);
            center.quiet=true;
            compare(center.popups.length,1);
            verify(center.popups[0]===urgent);
            verify(center.list.includes(ordinary));
            verify(center.list.includes(urgent));
            center.quiet=false;
            compare(center.popups.length,1,"old notifications are not replayed");
            ordinary.summary="new update";
            center.flushNoteUpdates();
            compare(center.popups.length,2);
        }
        function test_update_respects_do_not_disturb() {
            center.quiet = true;
            const note = deliver();
            compare(center.popups.length, 0);
            note.summary = "새 메시지 9개";
            center.flushNoteUpdates();
            compare(center.popups.length, 0, "do not disturb still holds the popup back");
            const urgent = deliver({urgency: 2});
            center.dismissPopup(urgent);
            urgent.summary = "배터리가 매우 부족합니다";
            center.flushNoteUpdates();
            compare(center.popups.length, 1, "critical updates still show");
        }
        function test_ordinary_burst_keeps_critical_popup_visible() {
            const urgent = deliver({urgency: 2});
            const normal = [];
            for (let i = 0; i < 6; ++i) normal.push(deliver());
            compare(center.popups.length, 4);
            verify(center.popups[0] === urgent);
            verify(center.popups[1] === normal[5]);
            verify(center.popups[2] === normal[4]);
            verify(center.popups[3] === normal[3]);
            compare(center.list.length, 7);
            compare(urgent.expireCalls, 0);
        }
        function test_pending_transient_replacement_survives_provisional_overflow() {
            const old=deliver({transient:true});
            deliver(); deliver(); deliver();
            deliver({},true);
            old.summary="replacement";
            center.flushNoteUpdates();
            compare(old.expireCalls,0);
            verify(center.popups.includes(old));
            compare(center.popups.length,4);
        }
        function test_full_critical_stack_keeps_ordinary_history_and_expires_transient() {
            const urgent = [];
            for (let i = 0; i < 4; ++i) urgent.push(deliver({urgency: 2}));
            const normal = deliver();
            const transient = deliver({transient: true});
            compare(center.popups.length, 4);
            verify(center.popups.every(note => urgent.includes(note)));
            verify(center.list.includes(normal));
            compare(normal.expireCalls, 0);
            compare(transient.expireCalls, 1);
            verify(!center.list.includes(transient));
            const next = deliver({urgency: 2});
            verify(center.popups[0] === next);
            verify(center.list.includes(urgent[0]));
            compare(urgent[0].expireCalls, 0);
        }
        function test_urgency_only_update_respects_quiet_mode() {
            center.quiet = true;
            const note = deliver();
            compare(center.popups.length, 0);
            note.urgency = 2;
            tryVerify(() => center.popups.length === 1 && center.popups[0] === note);
            note.urgency = 1;
            tryVerify(() => center.popups.length === 0);
            verify(center.list.includes(note));
            compare(note.expireCalls, 0);
        }
        function test_updated_entry_moves_to_the_top_of_history() {
            const older = deliver({summary: "처음"});
            const newer = deliver({summary: "두 번째"});
            compare(center.list[0], newer);
            wait(5);
            older.summary = "처음, 고침";
            center.flushNoteUpdates();
            compare(center.list[0], older);
            compare(center.list.length, 2);
        }
        function test_latest_presentation_survives_history_limit() {
            center.quiet = true;
            const first = deliver();
            const second = deliver();
            for (let i = 0; i < center.historyLimit - 1; i++) deliver();
            first.summary = "방금 갱신된 내용";
            center.flushNoteUpdates();
            // All of this can happen within one wall-clock millisecond.
            compare(center.list[0], first);
            center.pruneHistory();
            compare(center.count, center.historyLimit);
            compare(first.expireCalls, 0);
            compare(second.expireCalls, 1);
            verify(center.list.includes(first));
            verify(!center.list.includes(second));
            verify(center.arrivalOrder[second.id] === undefined);
        }
        function test_recency_is_independent_of_wall_clock() {
            center.quiet = true;
            const first = deliver();
            const second = deliver();
            first.body = "updated";
            center.flushNoteUpdates();
            // A wall-clock adjustment must not make the latest delivery old.
            center.arrived = ({[first.id]: 1, [second.id]: 999999});
            compare(center.list[0], first);
            compare(center.list[1], second);
        }
        function test_prune_waits_for_new_and_replaced_delivery_revisions() {
            center.quiet = true;
            const first = deliver();
            const second = deliver();
            for (let i = 0; i < center.historyLimit - 2; ++i) deliver();
            const newest = deliver({}, true);
            const previous = center.nextArrival;
            first.summary = "replacement";
            first.body = "final body";
            // Model the trackedNotifications signal's earlier queued prune.
            center.pruneHistory();
            compare(newest.expireCalls, 0);
            compare(center.nextArrival, previous);
            center.flushNoteUpdates();
            center.pruneHistory();
            compare(center.nextArrival, previous + 2);
            compare(center.list[0], first);
            verify(center.list.includes(newest));
            compare(second.expireCalls, 1);
            compare(center.count, center.historyLimit);
        }
        function test_transient_notify_signal_is_observed_at_batch_boundary() {
            center.quiet = true;
            const note = deliver({transient:true}, true);
            note.transientValue = false;
            center.flushNoteUpdates();
            compare(note.expireCalls, 0);
            verify(center.list.includes(note));
        }

        function test_saved_app_mute_loads_without_writing_and_keeps_critical_and_history() {
            const settings = createTemporaryObject(settingsComponent, root);
            settings.editingOptions = {notificationMutedApps: ["메신저"]};
            compare(settings.editingOptions.notificationMutedApps, ["메신저"]);
            const loaded = createTemporaryObject(centerComponent, root, {settings: settings});
            compare(loaded.settings, settings);
            compare(loaded.storedMutedApps, ["메신저"]);
            compare(loaded.mutedApps, ["메신저"], "a service created with saved settings adopts them");
            compare(settings.writes, 0, "starting never writes the settings file");
            // The shell binds the settings after the service exists.
            center.settings = settings;
            compare(center.mutedApps, ["메신저"]);
            const ordinary = deliver();
            const urgent = deliver({urgency: 2});
            const other = deliver({appName: "메일"});
            verify(!center.popups.includes(ordinary));
            verify(center.popups.includes(urgent), "critical notifications still pop up");
            verify(center.popups.includes(other));
            verify(center.list.includes(ordinary), "muting keeps history");
            compare(settings.writes, 0);
        }
        function test_app_mute_change_is_saved_and_unrelated_settings_do_not_replan() {
            const settings = createTemporaryObject(settingsComponent, root);
            center.settings = settings;
            const before = deliver();
            verify(center.popups.includes(before));
            verify(center.setAppMuted("메신저", true));
            compare(settings.writes, 1);
            compare(settings.editingOptions.notificationMutedApps, ["메신저"]);
            compare(center.mutedApps, ["메신저"]);
            verify(!center.popups.includes(before), "visible ordinary popups of the app are withdrawn");
            verify(center.list.includes(before));
            const popups = center.popups, muted = center.mutedApps;
            // Every settings write republishes the list; same contents, same choice.
            settings.editingOptions = Object.assign({}, settings.editingOptions,
                {notificationMutedApps: ["메신저"], memo: "x"});
            verify(center.mutedApps === muted);
            verify(center.popups === popups);
            // Unmuting works without any notification of that app in the list.
            before.dismiss();
            verify(!center.list.some(note => note.appName === "메신저"));
            verify(center.setAppMuted("메신저", false));
            compare(settings.writes, 2);
            compare(center.mutedApps, []);
            verify(!center.setAppMuted("메신저", true), "muting still needs a notification of that app");
            compare(settings.writes, 2);
            // An edit elsewhere (the settings page) is adopted.
            settings.editingOptions = {notificationMutedApps: ["메일"]};
            compare(center.mutedApps, ["메일"]);
            const fresh = deliver();
            verify(center.popups.includes(fresh));
        }
        function test_refused_app_mute_write_changes_nothing() {
            const settings = createTemporaryObject(settingsComponent, root);
            settings.accept = false;
            center.settings = settings;
            const note = deliver();
            verify(!center.setAppMuted("메신저", true));
            compare(center.mutedApps, []);
            verify(center.popups.includes(note));
            settings.settingsLoaded = false;
            settings.accept = true;
            verify(!center.setAppMuted("메신저", true), "nothing is written before the settings are read");
            compare(settings.writes, 0);
        }

        // 알림 보관 기간: in-memory history ages out by the saved period.
        function test_retention_ages_out_history_and_session_keeps_it() {
            const settings = createTemporaryObject(settingsComponent, root);
            center.settings = settings;
            const timer = findChild(center, "notificationRetentionCheck");
            verify(timer !== null);
            const old = deliver();
            const fresh = deliver();
            const urgent = deliver({urgency: 2});
            const kept = deliver({resident: true});
            const onScreen = deliver();
            for (const note of [old, fresh, urgent, kept]) center.forgetPopup(note);
            verify(center.popups.includes(onScreen));
            const times = Object.assign({}, center.arrived);
            // 40 minutes old now, 70 minutes old at `later`; fresh is 30 minutes old then.
            for (const note of [old, urgent, kept, onScreen]) times[note.id] -= 40 * 60000;
            center.arrived = times;
            const later = Date.now() + 30 * 60000;
            // The default keeps everything for the session and never wakes.
            compare(center.retentionMinutes, 0);
            compare(center.checkRetention(later + 365 * 86400000), 0);
            verify(!timer.running, "session retention schedules no check");
            compare(center.count, 5);

            settings.editingOptions = {notificationMutedApps: [], notificationRetentionMinutes: 60};
            compare(center.retentionMinutes, 60);
            tryVerify(() => timer.running, 1000, "one light check is scheduled");
            verify(timer.interval >= 60000 && timer.interval <= 3600000, String(timer.interval));
            verify(!timer.repeat);
            compare(center.checkRetention(later), 1);
            compare(old.expireCalls, 1);
            verify(!center.list.includes(old));
            for (const note of [fresh, urgent, kept, onScreen])
                verify(center.list.includes(note), "fresh, critical, resident and on-screen notes stay");
            // A popup that leaves the screen ages out at the next check.
            center.forgetPopup(onScreen);
            compare(center.checkRetention(later), 1);
            verify(!center.list.includes(onScreen));

            settings.editingOptions = {notificationMutedApps: [], notificationRetentionMinutes: 0};
            tryVerify(() => !timer.running, 1000, "back to the session: no more wakeups");
            compare(center.checkRetention(later + 365 * 86400000), 0);
            verify(center.list.includes(fresh));
            // An invalid stored value falls back to the session.
            settings.editingOptions = {notificationMutedApps: [], notificationRetentionMinutes: 5};
            compare(center.retentionMinutes, 0);
        }
        // 잠금 중 알림 내용 숨기기: on by default, follows the lock and the setting.
        function test_lock_privacy_follows_the_session_lock_and_setting() {
            verify(center.hideContentWhileLocked, "on without saved settings");
            verify(!center.contentHidden);
            center.locked = true;
            verify(center.contentHidden);
            const settings = createTemporaryObject(settingsComponent, root);
            settings.editingOptions = {notificationMutedApps: [], notificationLockPrivacy: false};
            center.settings = settings;
            verify(!center.hideContentWhileLocked);
            verify(!center.contentHidden, "turned off: locked cards keep their text");
            settings.editingOptions = {notificationMutedApps: [], notificationLockPrivacy: true};
            verify(center.contentHidden);
            center.locked = false;
            verify(!center.contentHidden, "unlocking restores the text");
            // While hidden, the icon lookup skips the sender's picture.
            const note = deliver({image: "file:///tmp/sender-photo.png"});
            compare(center.iconFor(note), "file:///tmp/sender-photo.png");
            compare(center.iconFor(note, true), "");
            verify(center.list.includes(note), "locking never drops history");
        }

        // C15
        function test_numeric_entities_are_decoded() {
            compare(center.clean("Don&#39;t &#x2603; &amp;lt; <b>x</b>"), "Don't ☃ &lt; x");
        }
    }
}
