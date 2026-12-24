// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell
import "shell/NotificationPolicy.js" as Policy

Item {
    id: root
    width: 640
    height: 800
    property int defaultCalls: 0
    property int actionCalls: 0
    property int dismissCalls: 0
    property int clearAllCalls: 0
    KoreanWrapFixture { id: koreanWrap }

    QtObject {
        id: notificationTheme
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property color stroke: "#c8adb5"
        property bool isDark: false
        property bool motionEnabled: true
        property bool reducedMotion: false
        property bool touchGesturesEnabled: true
        property bool fades: false
        property string motionBase: "house"
        property string motionDessert: "marshmallow"
        property var motionOverrides: ({})
        property real motionStrength: 1
        property real travel: 12
        property int radius: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? ms : 0; }
    }
    QtObject {
        id: notificationCenter
        property var list: []
        property var arrivalOrder: ({})
        property var readOrder: null
        property var mutedApps: []
        property var setAppMuted: null
        // Lock-screen privacy and retention, as NotifyCenter publishes them.
        property bool contentHidden: false
        property int retentionChecks: 0
        property var iconRequests: []
        function checkRetention() { retentionChecks++; return 0; }
        function markRead(targets) { readOrder = Policy.markRead(list, arrivalOrder, readOrder, targets); }
        function markUnread(targets) {
            const next = Policy.markUnread(list, arrivalOrder, readOrder, targets);
            if (next === readOrder) return false;
            readOrder = next;
            return true;
        }
        function clean(text) { return text || ""; }
        function iconFor(note, withoutImage) { iconRequests.push(withoutImage === true); return ""; }
        function age(note, date) { return "방금"; }
        function clearAll() { root.clearAllCalls++; list = []; }
    }
    QtObject {
        id: notificationState
        property var theme: notificationTheme
        property var notify: notificationCenter
        property var clock: ({date: new Date()})
        property string page: "notifications"
    }
    function note(id) {
        return {
            id: id || 1, urgency: 1, appName: "알림 테스트", summary: "완료한 작업",
            body: "알림을 옆으로 밀거나 세로로 스크롤하세요.", image: "", expireTimeout: 2,
            actions: [
                {identifier: "default", text: "열기", invoke: () => root.defaultCalls++},
                {identifier: "reply", text: "답장", invoke: () => root.actionCalls++}
            ],
            dismiss: function() {
                root.dismissCalls++;
                notificationCenter.list = notificationCenter.list.filter(item => item.id !== this.id);
            }
        };
    }
    Component {
        id: cardComponent
        Shell.ToastCard { x: 30; y: 30; width: 380; theme: notificationTheme; center: notificationCenter; note: root.note(1) }
    }
    Component {
        id: historyComponent
        Shell.Notifications { x: 30; y: 30; width: 380; height: 380; stateModel: notificationState }
    }
    Component { id: timedCenterComponent; Shell.NotifyCenter {} }
    Component {
        id: liveNoteComponent
        QtObject {
            id: liveNote
            property int notificationId: 81
            property bool tracked: true
            property string appName: "Mail"
            property string summary: "old"
            property string body: "old body"
            property int urgency: 1
            property bool resident: false
            property bool transientFlag: true
            property int expireTimeout: 5000
            property string appIcon: ""
            property string desktopEntry: ""
            property string image: ""
            property var actions: []
            property int expired: 0
            function expire() { expired++; tracked=false; }
            // QML reserves the name "id"; expose the external notification
            // interface via a stable object with live getters and signals.
            readonly property var note: ({
                get id() { return liveNote.notificationId; },
                get tracked() { return liveNote.tracked; },
                set tracked(value) { liveNote.tracked=value; },
                get appName() { return liveNote.appName; },
                get summary() { return liveNote.summary; },
                get body() { return liveNote.body; },
                get urgency() { return liveNote.urgency; },
                get resident() { return liveNote.resident; },
                get ["transient"]() { return liveNote.transientFlag; },
                get expireTimeout() { return liveNote.expireTimeout; },
                get appIcon() { return liveNote.appIcon; },
                get desktopEntry() { return liveNote.desktopEntry; },
                get image() { return liveNote.image; },
                get actions() { return liveNote.actions; },
                summaryChanged:liveNote.summaryChanged,
                bodyChanged:liveNote.bodyChanged,
                urgencyChanged:liveNote.urgencyChanged,
                appNameChanged:liveNote.appNameChanged,
                residentChanged:liveNote.residentChanged,
                transientChanged:liveNote.transientFlagChanged,
                expireTimeoutChanged:liveNote.expireTimeoutChanged,
                appIconChanged:liveNote.appIconChanged,
                desktopEntryChanged:liveNote.desktopEntryChanged,
                imageChanged:liveNote.imageChanged,
                actionsChanged:liveNote.actionsChanged,
                expire() { liveNote.expire(); }
            })
        }
    }
    Component {
        id: liveActionComponent
        QtObject {
            property string identifier: "reply"
            property string text: "Reply"
        }
    }
    SignalSpy { id: swiped; signalName: "swiped" }
    SignalSpy { id: expired; signalName: "expired" }
    SignalSpy { id: closeRequested; signalName: "closeRequested" }

    TestCase {
        name: "NotificationGestures"
        when: windowShown

        function init() {
            notificationTheme.motionEnabled = true;
            notificationTheme.reducedMotion = false;
            notificationTheme.touchGesturesEnabled = true;
            notificationTheme.fades = false;
            notificationTheme.motionBase = "house";
            notificationTheme.motionDessert = "marshmallow";
            notificationTheme.motionOverrides = ({});
            notificationTheme.travel = 12;
            root.defaultCalls = 0;
            root.actionCalls = 0;
            root.dismissCalls = 0;
            root.clearAllCalls = 0;
            Quickshell.clipboardText = "";
            notificationCenter.list = [];
            notificationCenter.arrivalOrder = ({});
            notificationCenter.readOrder = null;
            notificationCenter.mutedApps = [];
            notificationCenter.setAppMuted = null;
            notificationCenter.contentHidden = false;
            notificationCenter.retentionChecks = 0;
            notificationCenter.iconRequests = [];
            notificationState.page = "notifications";
            swiped.clear();
            expired.clear();
            closeRequested.clear();
            mouseMove(root, 620, 780);
        }
        function makeCard(properties) {
            const card = createTemporaryObject(cardComponent, root, properties || {});
            verify(card !== null);
            waitForRendering(card);
            swiped.target = card;
            expired.target = card;
            closeRequested.target = card;
            return card;
        }
        function horizontalDrag(card, startX, endX) {
            const seq = touchEvent(card);
            seq.press(0, card, startX, 34).commit();
            seq.move(0, card, startX + (endX - startX) / 3, 35).commit();
            wait(35);
            seq.move(0, card, endX, 35).commit();
            wait(35);
            seq.release(0, card, endX, 35).commit();
        }

        function test_replacement_batches_final_urgency_and_action_only_delivery() {
            const liveCenter=createTemporaryObject(timedCenterComponent,root);
            const server=findChild(liveCenter,"notificationServer");
            const value=createTemporaryObject(liveNoteComponent,root);
            server.track(value.note);
            server.notification(value.note);
            tryCompare(liveCenter,"nextArrival",1);
            liveCenter.quiet=true;
            // Initial transient has been expired by quiet; replace with a
            // live, non-transient delivery. The replacement publishes
            // transient before summary and urgency last. The old immediate
            // summary handler would expire the still-ordinary intermediate.
            // The final critical delivery must survive quiet mode.
            server.untrack(value.note);
            const next=createTemporaryObject(liveNoteComponent,root,{notificationId:82,transientFlag:false});
            server.track(next.note);
            server.notification(next.note);
            tryCompare(liveCenter,"nextArrival",2);
            const revision=liveCenter.arrivalOrder[82];
            next.transientFlag=true;
            next.summary="new";
            next.body="new body";
            next.urgency=2;
            compare(next.expired,0);
            tryCompare(liveCenter,"nextArrival",revision+1);
            compare(next.expired,0);
            verify(liveCenter.popups.includes(next.note));
            const after=liveCenter.arrivalOrder[82];
            const action=createTemporaryObject(liveActionComponent,root);
            next.actions=[action];
            tryCompare(liveCenter,"nextArrival",after+1);
            action.text="Open";
            tryCompare(liveCenter,"nextArrival",after+2);
            next.summary="retired";
            server.untrack(next.note);
            const replacement=createTemporaryObject(liveNoteComponent,root,{notificationId:82,urgency:2,transientFlag:false});
            server.track(replacement.note);
            server.notification(replacement.note);
            const latest=liveCenter.nextArrival;
            tryCompare(liveCenter,"nextArrival",latest+1);
            verify(liveCenter.popups.includes(replacement.note));
        }
        function test_history_pruning_only_publishes_changed_maps() {
            const liveCenter = createTemporaryObject(timedCenterComponent, root);
            verify(liveCenter !== null);
            const server = findChild(liveCenter, "notificationServer");
            verify(server !== null);
            const first = root.note(1), second = root.note(2);
            server.track(first);
            server.track(second);
            liveCenter.arrived = ({1: 100, 2: 200});
            liveCenter.arrivalOrder = ({1: 1, 2: 2});
            liveCenter.readOrder = ({1: 1, 2: 2});
            liveCenter.popups = [second];
            liveCenter.pruneHistory();
            let arrivedChanges = 0, orderChanges = 0, readChanges = 0, popupChanges = 0;
            liveCenter.arrivedChanged.connect(() => arrivedChanges++);
            liveCenter.arrivalOrderChanged.connect(() => orderChanges++);
            liveCenter.readOrderChanged.connect(() => readChanges++);
            liveCenter.popupsChanged.connect(() => popupChanges++);
            for (let i = 0; i < 5; ++i) liveCenter.pruneHistory();
            compare([arrivedChanges, orderChanges, readChanges, popupChanges], [0, 0, 0, 0]);
            server.untrack(first);
            liveCenter.pruneHistory();
            compare([arrivedChanges, orderChanges, readChanges, popupChanges], [1, 1, 1, 0]);
            compare(liveCenter.arrived[2], 200);
            compare(liveCenter.readOrder[2], 2);
            verify(liveCenter.arrivalOrder[1] === undefined);
            liveCenter.pruneHistory();
            compare([arrivedChanges, orderChanges, readChanges, popupChanges], [1, 1, 1, 0]);
        }

        function test_temporary_quiet_action_shared_state_and_keyboard() {
            const liveCenter = createTemporaryObject(timedCenterComponent, root);
            verify(liveCenter !== null);
            notificationState.notify = liveCenter;
            try {
                notificationTheme.reducedMotion = true;
                const history = createTemporaryObject(historyComponent, root, {width: 260, height: 480});
                verify(history !== null);
                waitForRendering(history);
                const toggle = findChild(history, "notificationTimedQuiet");
                tryVerify(() => toggle.visible && toggle.enabled && toggle.width >= 48 && toggle.height >= 48);
                compare(toggle.text, "1시간");
                toggle.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(liveCenter, "temporaryQuietRemaining", 60);
                tryCompare(toggle, "text", "임시 해제 · 60분");
                const other = createTemporaryObject(historyComponent, root, {width: 380, height: 480});
                verify(other !== null);
                const second = findChild(other, "notificationTimedQuiet");
                tryCompare(second, "text", "임시 해제 · 60분");
                second.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                tryCompare(liveCenter, "temporaryQuietRemaining", 0);
                tryCompare(toggle, "text", "1시간");
                liveCenter.quiet = true;
                tryCompare(toggle, "enabled", false);
                compare(toggle.text, "방해 금지 켜짐");
            } finally {
                notificationState.notify = notificationCenter;
            }
        }
        function test_held_quiet_toggle_does_not_reverse_another_outputs_choice() {
            const liveCenter = createTemporaryObject(timedCenterComponent, root);
            verify(liveCenter !== null);
            notificationState.notify = liveCenter;
            try {
                notificationTheme.reducedMotion = true;
                const history = createTemporaryObject(historyComponent, root, {width:260, height:480});
                verify(history !== null);
                const toggle = findChild(history, "notificationTimedQuiet");
                tryVerify(()=>toggle.visible && toggle.enabled);
                toggle.forceActiveFocus(Qt.TabFocusReason);
                keyPress(Qt.Key_Space);
                verify(toggle.pressed);
                verify(liveCenter.startTemporaryQuiet(15));
                keyRelease(Qt.Key_Space);
                compare(liveCenter.temporaryQuietRemaining,15);
                toggle.forceActiveFocus(Qt.TabFocusReason);
                keyPress(Qt.Key_Space);
                verify(liveCenter.stopTemporaryQuiet());
                verify(liveCenter.startTemporaryQuiet(30));
                keyRelease(Qt.Key_Space);
                compare(liveCenter.temporaryQuietRemaining,30);
                keyClick(Qt.Key_Space);
                tryCompare(liveCenter,"temporaryQuietRemaining",0);
                keyClick(Qt.Key_Return);
                tryCompare(liveCenter,"temporaryQuietRemaining",60);
            } finally {
                notificationState.notify = notificationCenter;
            }
        }
        function test_temporary_quiet_duration_presets_and_independent_manual_mode() {
            const liveCenter = createTemporaryObject(timedCenterComponent, root);
            verify(liveCenter !== null);
            notificationState.notify = liveCenter;
            try {
                notificationTheme.reducedMotion = true;
                const history = createTemporaryObject(historyComponent, root, {width:260, height:480});
                verify(history !== null);
                waitForRendering(history);
                const short = findChild(history, "notificationQuiet15");
                const half = findChild(history, "notificationQuiet30");
                const hour = findChild(history, "notificationTimedQuiet");
                const twoHours = findChild(history, "notificationQuiet120");
                tryVerify(() => short.visible && half.visible && hour.visible && twoHours.visible);
                for (const button of [short, half, hour, twoHours])
                    verify(button.width >= 48 && button.height >= 48);
                short.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                tryCompare(liveCenter, "temporaryQuietRemaining", 15);
                tryCompare(hour, "text", "임시 해제 · 15분");
                verify(hour.activeFocus);
                verify(!short.visible && !half.visible);
                const deadline = liveCenter.temporaryQuietUntil;
                verify(!liveCenter.startTemporaryQuiet(30));
                compare(liveCenter.temporaryQuietUntil, deadline);
                liveCenter.refreshTemporaryQuiet(deadline);
                compare(liveCenter.temporaryQuietRemaining, 0);
                tryVerify(() => half.visible && half.enabled);
                half.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(liveCenter, "temporaryQuietRemaining", 30);
                liveCenter.quiet = true;
                liveCenter.refreshTemporaryQuiet(liveCenter.temporaryQuietUntil);
                compare(liveCenter.temporaryQuietRemaining, 0);
                verify(liveCenter.effectiveQuiet);
                verify(!hour.enabled);
                verify(!short.visible && !half.visible);
                liveCenter.quiet = false;
                twoHours.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                tryCompare(liveCenter, "temporaryQuietRemaining", 120);
                verify(hour.activeFocus);
                verify(!twoHours.visible);
                liveCenter.refreshTemporaryQuiet(liveCenter.temporaryQuietUntil - 120 * 60000 - 1);
                compare(liveCenter.temporaryQuietRemaining, 0);
                for (const value of [0, 1, 16, 61, 121, "15", null, NaN])
                    verify(!liveCenter.startTemporaryQuiet(value));
                compare(liveCenter.temporaryQuietRemaining, 0);
                verify(liveCenter.startTemporaryQuiet());
                compare(liveCenter.temporaryQuietRemaining, 60);
            } finally {
                notificationState.notify = notificationCenter;
            }
        }
        function test_app_popup_mute_is_reversible_after_history_is_cleared() {
            notificationCenter.setAppMuted = (app,muted) => {
                notificationCenter.mutedApps = Policy.changeMutedApps(notificationCenter.mutedApps,app,muted);
            };
            const mail=root.note(1);
            mail.appName="메일";
            notificationCenter.list=[mail];
            const history=createTemporaryObject(historyComponent,root,{width:260,height:480});
            verify(history!==null);
            waitForRendering(history);
            const chip=findChild(history,"notificationFilter_메일");
            verify(chip.visible);
            mouseClick(chip);
            const mute=findChild(history,"notificationAppMute");
            tryVerify(()=>mute.visible && mute.width>=48 && mute.height>=48);
            mute.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(mute,"text","팝업 켜기");
            verify(chip.text.includes("팝업 꺼짐"));
            compare(notificationCenter.list.length,1);
            mail.dismiss();
            tryCompare(history,"selectedApp","메일");
            compare(findChild(history,"notificationHistory").count,0);
            verify(mute.visible);
            mute.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(history,"selectedApp","");
            verify(!mute.visible);
            verify(findChild(history,"notificationSearchToggle").activeFocus);
            compare(notificationCenter.mutedApps.length,0);
        }
        function test_app_mute_press_cannot_follow_a_changed_app() {
            notificationCenter.setAppMuted = (app,muted) => {
                notificationCenter.mutedApps = Policy.changeMutedApps(notificationCenter.mutedApps,app,muted);
            };
            const first=root.note(1), second=root.note(2);
            first.appName="메일"; second.appName="메신저";
            notificationCenter.list=[first,second];
            const history=createTemporaryObject(historyComponent,root,{width:260,height:480});
            verify(history!==null);
            history.selectedApp="메일";
            const mute=findChild(history,"notificationAppMute");
            tryVerify(()=>mute.visible && mute.enabled);
            waitForRendering(history);
            mousePress(mute);
            verify(mute.pressed);
            history.selectedApp="메신저";
            history.selectedApp="메일";
            mouseRelease(mute);
            compare(notificationCenter.mutedApps.length,0);
            mousePress(mute);
            verify(mute.pressed);
            history.selectedApp="메신저";
            mouseRelease(mute);
            compare(notificationCenter.mutedApps.length,0);
            mouseClick(mute);
            compare(notificationCenter.mutedApps,["메신저"]);
        }
        function test_empty_app_unmute_rechecks_selection_after_focus_transfer() {
            notificationCenter.setAppMuted = (app,muted) => {
                notificationCenter.mutedApps = Policy.changeMutedApps(notificationCenter.mutedApps,app,muted);
            };
            notificationCenter.mutedApps=["메일","메신저"];
            const history=createTemporaryObject(historyComponent,root,{width:260,height:480});
            verify(history!==null);
            history.selectedApp="메일";
            const mute=findChild(history,"notificationAppMute");
            const search=findChild(history,"notificationSearchToggle");
            tryVerify(()=>mute.visible && mute.enabled);
            mute.forceActiveFocus(Qt.TabFocusReason);
            verify(mute.activeFocus);
            const change=()=>{if(search.activeFocus) history.selectedApp="메신저";};
            search.activeFocusChanged.connect(change);
            try {
                keyClick(Qt.Key_Space);
                compare(history.selectedApp,"메신저");
                compare(notificationCenter.mutedApps,["메일","메신저"]);
            } finally {search.activeFocusChanged.disconnect(change);}
            mute.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(notificationCenter.mutedApps,["메일"]);
        }
        function test_history_actions_share_space_only_when_both_labels_fit() {
            tryVerify(() => koreanWrap.ready, 5000, "Use actual Korean glyph metrics on minimal CI images");
            const originalFamily = notificationTheme.fontFamily;
            notificationTheme.fontFamily = koreanWrap.family;
            try {
                checkActionLayout();
            } finally {
                notificationTheme.fontFamily = originalFamily;
            }
        }
        function checkActionLayout() {
            notificationCenter.list = [root.note(1), root.note(2)];
            notificationCenter.arrivalOrder = ({1:2, 2:1});
            notificationCenter.readOrder = ({});
            const history = createTemporaryObject(historyComponent, root, {width:440, height:650});
            const list = findChild(history, "notificationHistory");
            tryVerify(() => !!list.itemAtIndex(0));
            const card = list.itemAtIndex(0);
            const copy = findChild(card, "notificationCopyText");
            const read = findChild(card, "notificationMarkOneRead");
            const filter = findChild(history, "notificationUnreadToggle");
            const bulk = findChild(history, "notificationMarkRead");
            for (const [first, second] of [[copy, read], [filter, bulk]]) {
                tryVerify(() => first.mapToItem(history,0,0).y === second.mapToItem(history,0,0).y);
                verify(first.mapToItem(history,first.width,0).x <= second.mapToItem(history,0,0).x);
                for (const button of [first, second])
                    verify(button.height >= 48 && button.width >= button.implicitWidth);
            }
            const oldScale = notificationTheme.typeScale;
            try {
                notificationTheme.typeScale = ({caption:18, control:22, body:23});
                history.width = 240;
                tryVerify(() => copy.mapToItem(history,0,copy.height).y <= read.mapToItem(history,0,0).y);
                tryVerify(() => filter.mapToItem(history,0,filter.height).y <= bulk.mapToItem(history,0,0).y);
                compare(list.count, 2);
                compare(root.dismissCalls, 0);
            } finally {
                notificationTheme.typeScale = oldScale;
            }
        }

        function test_empty_app_unmute_retires_restored_focus_scope() {
            let calls=0;
            notificationCenter.setAppMuted = (app,muted) => {
                calls++;
                notificationCenter.mutedApps = Policy.changeMutedApps(notificationCenter.mutedApps,app,muted);
            };
            notificationCenter.mutedApps=["메일","메신저"];
            const history=createTemporaryObject(historyComponent,root,{width:260,height:480});
            verify(!!history);
            history.selectedApp="메일";
            const mute=findChild(history,"notificationAppMute");
            const search=findChild(history,"notificationSearchToggle");
            tryVerify(()=>mute.visible && mute.enabled);
            mute.forceActiveFocus(Qt.TabFocusReason);
            verify(mute.activeFocus);
            const change=()=>{
                if(search.activeFocus) {
                    history.selectedApp="메신저";
                    history.selectedApp="메일";
                }
            };
            search.activeFocusChanged.connect(change);
            try {
                keyClick(Qt.Key_Space);
                compare(history.selectedApp,"메일");
                compare(calls,0);
                compare(notificationCenter.mutedApps,["메일","메신저"]);
            } finally {search.activeFocusChanged.disconnect(change);}
            mute.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(calls,1);
            compare(notificationCenter.mutedApps,["메신저"]);
        }

        function test_app_mute_consumes_activation_before_observer_callbacks() {
            let calls=0, mute=null, nested=false;
            notificationCenter.setAppMuted = (app,muted) => {
                calls++;
                if(calls===1) mute.clicked();
                notificationCenter.mutedApps = Policy.changeMutedApps(notificationCenter.mutedApps,app,muted);
            };
            const mail=root.note(1);
            mail.appName="메일";
            notificationCenter.list=[mail];
            const history=createTemporaryObject(historyComponent,root,{width:260,height:480});
            verify(!!history);
            history.selectedApp="메일";
            mute=findChild(history,"notificationAppMute");
            tryVerify(()=>mute.visible && mute.enabled);
            waitForRendering(history);
            const reenter=()=>{
                if(mute.heldIntent===null && !nested) {
                    nested=true;
                    mute.clicked();
                }
            };
            mute.heldIntentChanged.connect(reenter);
            try {
                mouseClick(mute);
                verify(nested);
                compare(calls,1);
                compare(notificationCenter.mutedApps,["메일"]);
            } finally {mute.heldIntentChanged.disconnect(reenter);}
            mouseClick(mute);
            compare(calls,2);
            compare(notificationCenter.mutedApps.length,0);
        }

        function test_mark_read_press_retires_when_equivalent_app_scope_changes() {
            const first=root.note(1);
            first.appName="메일";
            notificationCenter.list=[first];
            notificationCenter.arrivalOrder=({1:1});
            notificationCenter.readOrder=({});
            const history=createTemporaryObject(historyComponent,root,{width:320,height:540});
            verify(!!history);
            history.selectedApp="메일";
            const mark=findChild(history,"notificationMarkRead");
            tryVerify(()=>mark.visible && mark.enabled);
            waitForRendering(history);
            mousePress(mark);
            verify(mark.pressed);
            history.selectedApp="";
            history.selectedApp="메일";
            mouseRelease(mark);
            verify(notificationCenter.readOrder[1]===undefined);
            verify(mark.visible);
            mouseClick(mark);
            compare(notificationCenter.readOrder[1],1);
            compare(root.dismissCalls,0);
            compare(notificationCenter.list.length,1);
        }

        function test_search_mark_read_press_retires_when_query_matches_same_delivery() {
            const first=root.note(1);
            first.appName="메일"; first.summary="회의 PDF";
            notificationCenter.list=[first];
            notificationCenter.arrivalOrder=({1:1});
            notificationCenter.readOrder=({});
            const history=createTemporaryObject(historyComponent,root,{width:320,height:540});
            verify(!!history);
            history.openSearch();
            const field=findChild(history,"notificationSearch");
            const mark=findChild(history,"notificationMarkRead");
            field.text="회의";
            tryVerify(()=>mark.visible && mark.enabled);
            waitForRendering(history);
            mousePress(mark);
            verify(mark.pressed);
            field.text="PDF";
            mouseRelease(mark);
            verify(notificationCenter.readOrder[1]===undefined);
            verify(mark.visible);
            mouseClick(mark);
            compare(notificationCenter.readOrder[1],1);
            compare(root.dismissCalls,0);
            compare(notificationCenter.list.length,1);
        }

        function test_mark_read_keeps_notifications_and_limits_app_scope() {
            const first = root.note(1), second = root.note(2);
            first.appName = "메일";
            second.appName = "메신저";
            notificationCenter.list = [first, second];
            notificationCenter.arrivalOrder = ({1:1, 2:2});
            notificationCenter.readOrder = ({});
            const history = createTemporaryObject(historyComponent, root, {width:260,height:480});
            verify(history !== null);
            waitForRendering(history);
            const mark = findChild(history,"notificationMarkRead");
            const list = findChild(history,"notificationHistory");
            tryCompare(mark,"visible",true);
            verify(mark.width >= 48 && mark.height >= 48);
            history.selectedApp = "메일";
            tryCompare(list,"count",1);
            tryCompare(mark,"text","읽음 처리 · 1개");
            mark.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(mark,"visible",false);
            compare(notificationCenter.readOrder[1],1);
            verify(notificationCenter.readOrder[2] === undefined);
            compare(root.dismissCalls,0);
            compare(notificationCenter.list.length,2);
            history.selectedApp = "";
            tryCompare(mark,"visible",true);
            mouseClick(mark);
            tryCompare(mark,"visible",false);
            compare(notificationCenter.readOrder[2],2);
            compare(list.count,2);
            compare(root.dismissCalls,0);
        }
        function test_unread_filter_composes_with_search_and_app_without_dismissal() {
            const first = root.note(1), second = root.note(2), third = root.note(3);
            first.appName = "메일";
            first.summary = "회의 PDF";
            second.appName = "메일";
            second.summary = "회의 PDF";
            third.appName = "채팅";
            third.summary = "다른 알림";
            notificationCenter.list = [first, second, third];
            notificationCenter.arrivalOrder = ({1:3,2:2,3:1});
            notificationCenter.readOrder = ({1:3});
            const history = createTemporaryObject(historyComponent, root, {width:280,height:480});
            verify(!!history);
            waitForRendering(history);
            const toggle = findChild(history,"notificationUnreadToggle");
            const list = findChild(history,"notificationHistory");
            const clear = findChild(history,"notificationClearAll");
            const mark = findChild(history,"notificationMarkRead");
            verify(!!toggle && !!list && !!clear && !!mark);
            verify(toggle.visible && toggle.width >= 48 && toggle.height >= 48);
            compare(list.count,3);
            mouseClick(clear);
            tryCompare(clear,"armed",true);
            mouseClick(toggle);
            tryCompare(history,"unreadOnly",true);
            tryCompare(list,"count",2);
            verify(toggle.Accessible.checked);
            verify(!clear.armed && !clear.visible);
            history.selectedApp = "메일";
            tryCompare(list,"count",1);
            list.forceLayout();
            const kept = list.itemAtIndex(0);
            verify(!!kept);
            compare(kept.note,second);
            history.openSearch();
            const field = findChild(history,"notificationSearch");
            verify(!!field);
            field.text = "회의 ＰＤＦ";
            tryCompare(list,"count",1);
            compare(list.itemAtIndex(0),kept);
            verify(mark.visible);
            compare(mark.text,"검색 결과 읽음 · 1개");
            keyClick(Qt.Key_Escape);
            tryCompare(field,"text","");
            keyClick(Qt.Key_Escape);
            tryCompare(history,"searchOpen",false);
            verify(history.unreadOnly);
            // Read acknowledgement from a different output updates the view.
            notificationCenter.readOrder = ({1:3,2:2});
            tryCompare(list,"count",0);
            verify(findChild(history,"notificationEmptyMessage").text.includes("읽지 않은"));
            verify(toggle.visible);
            // A replacement with the same ID but a new delivery is unread.
            notificationCenter.arrivalOrder = ({1:4,2:2,3:1});
            tryCompare(list,"count",1);
            list.forceLayout();
            compare(list.itemAtIndex(0).note,first);
            tryCompare(mark,"visible",true);
            mark.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(list,"count",0);
            tryCompare(toggle,"activeFocus",true);
            compare(notificationCenter.readOrder[1],4);
            verify(notificationCenter.readOrder[3] === undefined);
            keyClick(Qt.Key_Escape);
            tryCompare(history,"unreadOnly",false);
            tryCompare(list,"count",2);
            verify(clear.visible);
            compare(notificationCenter.list.length,3);
            compare(root.dismissCalls,0);
        }
        function test_search_mark_read_is_scoped_and_guards_changed_deliveries() {
            const first = root.note(1), second = root.note(2), third = root.note(3);
            first.appName = "메일"; first.summary = "회의 PDF";
            second.appName = "채팅"; second.summary = "회의 PDF";
            third.appName = "메일"; third.summary = "다른 소식";
            notificationCenter.list = [first, second, third];
            notificationCenter.arrivalOrder = ({1:1,2:2,3:3});
            notificationCenter.readOrder = ({});
            const history = createTemporaryObject(historyComponent, root, {width:320,height:540});
            verify(!!history);
            waitForRendering(history);
            const mark = findChild(history,"notificationMarkRead");
            const field = findChild(history,"notificationSearch");
            const list = findChild(history,"notificationHistory");
            history.selectedApp = "메일";
            history.openSearch();
            tryCompare(mark,"visible",false);
            field.text = "회의 ＰＤＦ";
            tryCompare(mark,"visible",true);
            tryCompare(mark,"text","검색 결과 읽음 · 1개");
            tryCompare(list,"count",1);
            verify(!findChild(history,"notificationClearAll").visible);
            mousePress(mark);
            notificationCenter.arrivalOrder = ({1:4,2:2,3:3});
            mouseRelease(mark);
            verify(notificationCenter.readOrder[1] === undefined, "replacement during press is not acknowledged");
            mouseClick(mark);
            tryCompare(mark,"visible",false);
            compare(notificationCenter.readOrder[1],4);
            verify(notificationCenter.readOrder[2] === undefined);
            verify(notificationCenter.readOrder[3] === undefined);
            verify(field.activeFocus);
            compare(list.count,1, "read history remains in ordinary search");
            compare(root.dismissCalls,0);
            compare(notificationCenter.list.length,3);
            history.selectedApp = "";
            tryCompare(mark,"visible",true);
            history.unreadOnly = true;
            tryCompare(list,"count",1);
            mark.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(list,"count",0);
            compare(notificationCenter.readOrder[2],2);
            verify(notificationCenter.readOrder[3] === undefined);
            verify(field.activeFocus);
            field.text = " ";
            tryCompare(mark,"visible",false);
            compare(notificationCenter.list.length,3);
            compare(root.dismissCalls,0);
        }

        function test_unread_filter_is_not_offered_when_read_state_is_unavailable() {
            notificationCenter.list = [root.note(1)];
            const history = createTemporaryObject(historyComponent, root);
            verify(!!history);
            const toggle = findChild(history,"notificationUnreadToggle");
            verify(!!toggle);
            verify(!toggle.visible);
            compare(findChild(history,"notificationHistory").count,1);
        }
        function test_touch_tracks_finger_then_commits_without_activation() {
            const card = makeCard();
            const seq = touchEvent(card);
            seq.press(0, card, 90, 36).commit();
            seq.move(0, card, 130, 37).commit();
            wait(20);
            seq.move(0, card, 260, 37).commit();
            wait(20);
            verify(card.dragOffset > 140, "card follows the finger before release");
            compare(swiped.count, 0);
            seq.release(0, card, 260, 37).commit();
            tryCompare(swiped, "count", 1);
            compare(root.defaultCalls, 0, "swipe must not open a notification");
            compare(root.actionCalls, 0);
        }

        function test_swipe_started_on_action_does_not_invoke_it() {
            const card = makeCard();
            const action = findChild(card, "notificationAction");
            const start = action.mapToItem(card, action.width / 2, action.height / 2);
            const seq = touchEvent(card);
            seq.press(0, card, start.x, start.y).commit();
            seq.move(0, card, start.x + 40, start.y).commit();
            wait(30);
            seq.move(0, card, start.x + 150, start.y).commit();
            wait(30);
            seq.release(0, card, start.x + 150, start.y).commit();
            tryCompare(swiped, "count", 1);
            compare(root.actionCalls, 0, "drag release never clicks the action underneath");
            compare(root.defaultCalls, 0);
        }

        function test_short_drag_returns_without_action() {
            const card = makeCard();
            const seq = touchEvent(card);
            seq.press(0, card, 90, 36).commit();
            seq.move(0, card, 115, 36).commit();
            wait(80);
            seq.move(0, card, 134, 36).commit();
            wait(80);
            verify(card.dragOffset > 20);
            seq.release(0, card, 134, 36).commit();
            tryCompare(card, "dragOffset", 0);
            compare(swiped.count, 0);
            compare(root.defaultCalls, 0);
            mouseClick(card, 100, 36);
            compare(root.defaultCalls, 1, "a fresh tap works after cancellation");
        }

        function test_recipe_change_during_claimed_swipe_does_not_dismiss() {
            const card = makeCard();
            const swipe = findChild(card, "notificationSwipe");
            const touch = touchEvent(card);
            touch.press(0, card, 90, 36).commit();
            wait(20);
            touch.move(0, card, 130, 36).commit();
            wait(20);
            touch.move(0, card, 260, 36).commit();
            wait(20);
            verify(swipe.active && card.dragOffset > 100);
            notificationTheme.motionOverrides = {notificationsGestureSpring: 0};
            compare(swipe.active, false);
            compare(card.dragOffset, 0);
            touch.release(0, card, 260, 36).commit();
            wait(100);
            compare(swiped.count, 0);
            compare(root.defaultCalls, 0);
            horizontalDrag(card, 260, 70);
            tryCompare(swiped, "count", 1);
        }
        function test_animated_cancellation_returns_to_rest() {
            notificationTheme.motionEnabled = true;
            notificationTheme.travel = 12;
            const card = makeCard();
            const seq = touchEvent(card);
            seq.press(0, card, 90, 36).commit();
            seq.move(0, card, 115, 36).commit();
            wait(30);
            seq.move(0, card, 134, 36).commit();
            wait(30);
            seq.release(0, card, 134, 36).commit();
            verify(card.dragOffset > 0, "the return starts from the released position");
            tryCompare(card, "dragOffset", 0, 1000);
            compare(swiped.count, 0);
            compare(root.defaultCalls, 0);
        }

        function test_long_notification_expansion_is_accessible_and_does_not_activate() {
            const value = root.note(81);
            value.body = "길게 작성된 알림 본문입니다. ".repeat(45);
            value.expireTimeout = 2000;
            const card = makeCard({floating: true, note: value});
            card.finishEntrance();
            const expand = findChild(card, "notificationExpandBody");
            const body = findChild(card, "notificationBody");
            const timer = findChild(card, "notificationExpiry");
            tryCompare(expand, "visible", true);
            const collapsed = card.height;
            compare(body.maximumLineCount, 3);
            mouseClick(expand);
            compare(card.bodyExpanded, true);
            compare(body.maximumLineCount, 24);
            verify(body.mapToItem(body.parent, 0, 0).y < 0, "the expanding body has an anchored spatial entry");
            tryVerify(() => card.height > collapsed);
            compare(timer.running, false);
            compare(root.defaultCalls, 0);
            tryCompare(card, "expandingBody", false, 2000);
            compare(card.bodyReveal, 1);
            fuzzyCompare(body.mapToItem(body.parent, 0, 0).y, 0, 0.001);
            notificationTheme.reducedMotion = true;
            compare(card.bodyExpanded, true);
            mouseClick(expand);
            compare(card.bodyExpanded, false);
            verify(!card.expandingBody, "reduced motion settles immediately");
            fuzzyCompare(body.mapToItem(body.parent, 0, 0).y, 0, 0.001);
            tryVerify(() => Math.abs(card.height - collapsed) < 1);
            compare(root.defaultCalls, 0);
            compare(swiped.count, 0);
        }
        function test_locked_card_shows_only_the_app_name_until_unlock() {
            const value = root.note(70);
            value.image = "file:///tmp/sender-photo.png";
            const card = makeCard();
            card.note = value;
            const summary = findChild(card, "notificationSummary");
            const body = findChild(card, "notificationBody");
            const meta = findChild(card, "notificationHeaderMeta");
            const actions = findChild(card, "notificationActions");
            const surface = findChild(card, "notificationSurface");
            verify(summary && body && meta && actions && surface);
            compare(summary.text, "완료한 작업");
            verify(body.text.length > 0);
            verify(actions.visible);
            compare(notificationCenter.iconRequests[notificationCenter.iconRequests.length - 1], false);

            notificationCenter.contentHidden = true;
            compare(summary.text, "새 알림");
            compare(body.text, "");
            verify(meta.text.includes("알림 테스트"), "the app name stays visible");
            tryCompare(actions, "visible", false);
            compare(notificationCenter.iconRequests[notificationCenter.iconRequests.length - 1], true,
                    "only the app's own icon, never the sender's picture");
            const spoken = surface.Accessible.name;
            verify(spoken.includes("알림 테스트") && spoken.includes("새 알림"));
            verify(!spoken.includes("완료한 작업") && !spoken.includes("스크롤"), spoken);
            compare(card.copyableText, "");
            // A hidden card opens nothing in the app.
            verify(!card.activate());
            mouseClick(surface, 60, 20);
            compare(root.defaultCalls, 0);

            notificationCenter.contentHidden = false;
            compare(summary.text, "완료한 작업");
            verify(body.text.length > 0);
            tryCompare(actions, "visible", true);
            compare(notificationCenter.iconRequests[notificationCenter.iconRequests.length - 1], false);
            verify(surface.Accessible.name.includes("완료한 작업"));
        }
        function test_history_page_checks_retention_when_it_opens() {
            const history = createTemporaryObject(historyComponent, root, {width: 380, height: 480});
            verify(history !== null);
            waitForRendering(history);
            compare(notificationCenter.retentionChecks, 1, "checked once when first shown");
            history.visible = false;
            compare(notificationCenter.retentionChecks, 1, "hiding checks nothing");
            history.visible = true;
            compare(notificationCenter.retentionChecks, 2, "checked again on every open");
        }
        function test_read_seal_distinguishes_current_delivery_and_critical_status() {
            const value = root.note(90);
            value.urgency = 2;
            notificationCenter.list = [value];
            notificationCenter.arrivalOrder = ({90:1});
            notificationCenter.readOrder = ({});
            const row = makeCard({historyReadEnabled:true});
            row.note = value;
            const seal = findChild(row,"notificationReadSeal");
            const meta = findChild(row,"notificationHeaderMeta");
            const surface = findChild(row,"notificationSurface");
            verify(seal && meta && surface);
            tryVerify(() => seal.visible && !seal.acknowledged);
            verify(meta.text.startsWith("중요"));
            verify(surface.Accessible.name.includes("중요 알림"));
            const badgeSize = Qt.size(seal.width,seal.height);
            notificationCenter.readOrder = ({90:1});
            tryVerify(() => seal.visible && seal.acknowledged);
            verify(surface.Accessible.name.includes("읽은 알림"));
            compare(Qt.size(seal.width,seal.height),badgeSize);
            notificationCenter.arrivalOrder = ({90:2});
            tryVerify(() => seal.visible && !seal.acknowledged);
            notificationCenter.readOrder = null;
            tryCompare(seal,"visible",false);
            notificationCenter.readOrder = ({90:2});
            tryVerify(() => seal.visible && seal.acknowledged);
            notificationCenter.list = [root.note(90)];
            tryCompare(seal,"visible",false);
            row.floating = true;
            compare(seal.visible,false);
            compare(root.dismissCalls,0);
            compare(root.defaultCalls,0);
        }
        function test_held_notification_actions_do_not_cross_delivery_revision() {
            notificationTheme.motionEnabled = false;
            const value=root.note(94);
            notificationCenter.list=[value];
            notificationCenter.arrivalOrder=({94:1});
            const row=makeCard({historyCopyEnabled:true});
            // Assign the fixture in QML to preserve the delivered object's identity.
            row.note=value;
            waitForRendering(row);
            const copy=findChild(row,"notificationCopyText");
            const close=findChild(row,"notificationClose");
            const action=findChild(row,"notificationAction");
            mousePress(copy);
            notificationCenter.arrivalOrder=({94:2});
            mouseRelease(copy);
            compare(Quickshell.clipboardText,"");
            mousePress(action);
            notificationCenter.arrivalOrder=({94:3});
            mouseRelease(action);
            compare(root.actionCalls,0);
            mousePress(close);
            notificationCenter.arrivalOrder=({94:4});
            mouseRelease(close);
            compare(closeRequested.count,0);
            mousePress(row,100,34);
            notificationCenter.arrivalOrder=({94:5});
            mouseRelease(row,100,34);
            compare(root.defaultCalls,0);
            mouseClick(copy);
            verify(Quickshell.clipboardText.length>0);
            mouseClick(action);
            compare(root.actionCalls,1);
            mouseClick(close);
            tryCompare(closeRequested,"count",1);
        }

        function test_presentation_loss_invalidates_every_notification_action() {
            notificationTheme.motionEnabled=false;
            const value=root.note(94);
            notificationCenter.list=[value];
            notificationCenter.arrivalOrder=({94:1});
            notificationCenter.readOrder=({});
            const row=makeCard({historyCopyEnabled:true,historyReadEnabled:true});
            row.note=value;
            waitForRendering(row);
            const action=value.actions[1];
            for (const boundary of ["visible","enabled"]) {
                const old=row.deliveryTarget();
                const oldDefault=row.deliveryTarget(row.defaultAction());
                const oldAction=row.deliveryTarget(action);
                const oldRead=row.historyReadTarget;
                row[boundary]=false;
                verify(!row.activate());
                verify(!row.copyContents());
                verify(!row.markHistoryRead(oldRead));
                row[boundary]=true;
                verify(!row.activate(oldDefault));
                verify(!row.copyContents(old));
                verify(!row.invokeAction(action,oldAction));
                verify(!row.markHistoryRead(oldRead));
                row.requestClose(old);
                verify(!row.dismissing);
            }
            compare(root.defaultCalls,0);
            compare(root.actionCalls,0);
            compare(closeRequested.count,0);
            verify(row.copyContents(row.deliveryTarget()));
            verify(row.markHistoryRead(row.historyReadTarget));
            verify(row.invokeAction(action,row.deliveryTarget(action)));
            compare(root.actionCalls,1);
        }
        function test_body_reading_is_owned_by_current_delivery() {
            notificationTheme.motionEnabled = false;
            const value = root.note(96);
            value.body = "긴 알림 본문입니다. ".repeat(70);
            value.expireTimeout = 30000;
            notificationCenter.arrivalOrder = ({96:1});
            const card = makeCard({floating:true, note:value});
            const expand = findChild(card, "notificationExpandBody");
            tryVerify(() => expand.visible);
            mouseClick(expand);
            verify(card.bodyExpanded);
            compare(card.popupReadingState, "held");
            const old = card.bodyIntent();
            notificationCenter.arrivalOrder = ({96:2});
            compare(card.bodyExpanded, false);
            compare(card.collapsedBodyHeight, 0);
            verify(!card.toggleBody(old));
            const fresh = card.bodyIntent();
            verify(card.toggleBody(fresh));
            verify(!card.toggleBody(fresh), "one observed action cannot flip twice");
            verify(card.bodyExpanded);
            const held = card.bodyIntent();
            card.visible = false;
            card.visible = true;
            verify(!card.toggleBody(held), "hidden interval invalidates a held action");
            verify(card.toggleBody(card.bodyIntent()));
            verify(!card.bodyExpanded);
            verify(!card.expandingBody);
            compare(root.defaultCalls, 0);
        }

        function test_expand_press_cannot_act_on_replaced_delivery() {
            notificationTheme.motionEnabled = false;
            const value = root.note(97);
            value.body = "unbroken_".repeat(160);
            value.expireTimeout = 30000;
            notificationCenter.arrivalOrder = ({97:1});
            const card = makeCard({floating:true,note:value});
            const expand = findChild(card, "notificationExpandBody");
            tryVerify(() => expand.visible);
            mousePress(expand);
            notificationCenter.arrivalOrder = ({97:2});
            mouseRelease(expand);
            compare(card.bodyExpanded, false);
            mouseClick(expand);
            compare(card.bodyExpanded, true);
            const body = findChild(card, "notificationBody");
            verify(body.contentWidth <= body.width + 1);
        }

        function test_uncommitted_swipe_cannot_dismiss_replacement() {
            notificationTheme.motionEnabled = false;
            const value=root.note(95);
            notificationCenter.arrivalOrder=({95:1});
            const row=makeCard({note:value});
            const seq=touchEvent(row);
            seq.press(0,row,50,34).commit();
            seq.move(0,row,180,34).commit();
            wait(35);
            notificationCenter.arrivalOrder=({95:2});
            seq.move(0,row,330,34).commit();
            wait(35);
            seq.release(0,row,330,34).commit();
            compare(swiped.count,0);
            compare(root.defaultCalls,0);
            tryCompare(row,"restingOffset",0);
            horizontalDrag(row,50,330);
            tryCompare(swiped,"count",1);
        }

        function test_copy_feedback_resets_for_same_content_redelivery_and_hide() {
            const value = root.note(94);
            notificationCenter.list = [value];
            notificationCenter.arrivalOrder = ({94:1});
            const row = makeCard({historyCopyEnabled:true});
            row.note = value;
            const button = findChild(row,"notificationCopyText");
            verify(row.copyContents());
            compare(button.text,"복사했습니다");
            verify(button.accent);
            const copiedText = Quickshell.clipboardText;
            notificationCenter.arrivalOrder = ({94:2});
            tryCompare(button,"text","내용 복사");
            verify(!button.accent);
            compare(Quickshell.clipboardText,copiedText);
            verify(row.copyContents());
            row.visible = false;
            compare(row.copied,false);
            verify(!row.copyContents());
            row.visible = true;
            compare(button.text,"내용 복사");
            compare(root.defaultCalls,0);
            compare(root.dismissCalls,0);
        }
        function test_empty_history_hints_fit_and_follow_existing_filters() {
            notificationTheme.reducedMotion = true;
            const history = createTemporaryObject(historyComponent,root,{width:400,height:680});
            verify(!!history);
            const hint = findChild(history,"notificationEmptyHint");
            const message = findChild(history,"notificationEmptyMessage");
            const list = findChild(history,"notificationHistory");
            verify(hint && message && list);
            compare(hint.text,"");
            history.openSearch();
            const field = findChild(history,"notificationSearch");
            field.text = "없음";
            tryVerify(() => hint.visible && hint.text.includes("검색어"));
            verify(hint.y >= message.y + message.height);
            verify(hint.y + hint.height <= list.height);
            history.height = 170;
            tryCompare(hint,"visible",false);
            history.height = 680;
            tryCompare(hint,"visible",true);
            history.closeSearch();
            compare(hint.text,"");
            const value = root.note(91);
            notificationCenter.list = [value];
            notificationCenter.arrivalOrder = ({91:1});
            notificationCenter.readOrder = ({91:1});
            history.unreadOnly = true;
            tryVerify(() => hint.visible && hint.text.includes("새 알림만"));
            compare(list.count,0);
            compare(notificationCenter.list.length,1);
            compare(root.dismissCalls,0);
        }
        function test_history_copy_full_text_without_activation_or_dismissal() {
            const value = root.note(93);
            value.summary = "<b>제목</b>";
            value.body = "첫 줄<br/>둘째 &amp; " + "긴 본문 ".repeat(100);
            notificationCenter.list = [value];
            notificationTheme.motionEnabled = false;
            const history = createTemporaryObject(historyComponent, root, {width: 280, height: 650});
            verify(history !== null);
            const list = findChild(history, "notificationHistory");
            tryCompare(list, "count", 1);
            tryVerify(() => list.itemAtIndex(0) !== null);
            const row = list.itemAtIndex(0);
            const copy = findChild(row, "notificationCopyText");
            verify(copy !== null && copy.visible);
            tryVerify(() => copy.width >= 48 && copy.height >= 48);
            copy.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText, "제목\n첫 줄\n둘째 & " + "긴 본문 ".repeat(100));
            compare(copy.text, "복사했습니다");
            compare(root.defaultCalls, 0);
            compare(root.actionCalls, 0);
            compare(root.dismissCalls, 0);
            compare(notificationState.page, "notifications");
            compare(notificationCenter.list.length, 1);
            keyClick(Qt.Key_Space);
            compare(root.defaultCalls, 0);
            const stale = makeCard({historyCopyEnabled: true, note: value});
            const other = root.note(93);
            other.body = "새 알림";
            notificationCenter.list = [other];
            verify(!stale.copyContents(), "a stale row must not copy an already replaced notification");
        }
        function test_individual_read_preserves_other_deliveries_and_history() {
            const first = root.note(1), second = root.note(2);
            first.summary = "회의 PDF";
            second.summary = "회의 메모";
            notificationCenter.list = [first, second];
            notificationCenter.arrivalOrder = ({1:2, 2:1});
            notificationCenter.readOrder = ({});
            notificationTheme.motionEnabled = false;
            const history = createTemporaryObject(historyComponent, root, {width:280,height:750});
            verify(!!history);
            waitForRendering(history);
            const list = findChild(history,"notificationHistory");
            history.openSearch();
            const field = findChild(history,"notificationSearch");
            field.text = "회의";
            tryCompare(list,"count",2);
            tryVerify(() => list.itemAtIndex(0) !== null);
            const row = list.itemAtIndex(0);
            const mark = findChild(row,"notificationMarkOneRead");
            verify(!!mark);
            tryVerify(() => mark.visible && mark.width >= 48 && mark.height >= 48);
            mousePress(mark);
            notificationCenter.arrivalOrder = ({1:3, 2:1});
            mouseRelease(mark);
            verify(notificationCenter.readOrder[1] === undefined, "a new delivery during a press must not be acknowledged");
            mark.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(mark,"visible",false);
            compare(notificationCenter.readOrder[1],3);
            verify(notificationCenter.readOrder[2] === undefined);
            compare(list.count,2);
            compare(notificationCenter.list.length,2);
            compare(root.defaultCalls,0);
            compare(root.actionCalls,0);
            compare(root.dismissCalls,0);
            compare(notificationState.page,"notifications");
            verify(row.activeFocus);

            history.unreadOnly = true;
            tryCompare(list,"count",1);
            tryVerify(() => list.itemAtIndex(0) !== null && list.itemAtIndex(0).note === second);
            const other = list.itemAtIndex(0);
            const otherMark = findChild(other,"notificationMarkOneRead");
            tryVerify(() => !!otherMark && otherMark.visible);
            otherMark.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(list,"count",0);
            compare(notificationCenter.readOrder[2],1);
            compare(notificationCenter.list.length,2);
            compare(root.dismissCalls,0);
            verify(findChild(history,"notificationUnreadToggle").activeFocus);
        }
        function test_mark_unread_restores_unread_filter_without_opening_or_dismissing() {
            const first = root.note(1), other = root.note(2);
            first.summary = "회의 PDF";
            other.summary = "회의 메모";
            notificationCenter.list = [first, other];
            notificationCenter.arrivalOrder = ({1:3,2:2});
            notificationCenter.readOrder = ({1:3,2:2});
            notificationTheme.motionEnabled = false;
            const history = createTemporaryObject(historyComponent, root, {width:280,height:750});
            verify(!!history);
            waitForRendering(history);
            const list = findChild(history,"notificationHistory");
            tryVerify(() => list.itemAtIndex(0) !== null);
            const row = list.itemAtIndex(0);
            const unread = findChild(row,"notificationMarkOneUnread");
            tryVerify(() => unread.visible && unread.width >= 48 && unread.height >= 48);
            verify(!findChild(row,"notificationMarkOneRead").visible);
            const old = row.historyUnreadTarget;
            notificationCenter.arrivalOrder = ({1:4,2:2});
            notificationCenter.readOrder = ({1:4,2:2});
            verify(!row.markHistoryUnread(old), "old delivery cannot undo a later read");
            unread.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(unread,"visible",false);
            verify(notificationCenter.readOrder[1] === undefined);
            compare(notificationCenter.readOrder[2],2);
            verify(row.activeFocus);
            history.unreadOnly = true;
            tryCompare(list,"count",1);
            tryVerify(() => list.itemAtIndex(0) !== null && list.itemAtIndex(0).note === first);
            compare(root.defaultCalls,0);
            compare(root.actionCalls,0);
            compare(root.dismissCalls,0);
            compare(notificationState.page,"notifications");
            const popup = makeCard({floating:true,historyReadEnabled:true});
            popup.note = other;
            verify(!findChild(popup,"notificationMarkOneUnread").visible);
        }
        function test_individual_read_is_history_only_and_rejects_stale_identity() {
            const first = root.note(1);
            notificationCenter.list = [first];
            notificationCenter.arrivalOrder = ({1:1});
            notificationCenter.readOrder = ({});
            const popup = makeCard({floating:true,historyReadEnabled:true});
            popup.note = first;
            verify(!findChild(popup,"notificationMarkOneRead").visible);
            const row = makeCard({historyReadEnabled:true});
            // Assign the fixture in QML to preserve the delivered object's identity.
            row.note = first;
            const mark = findChild(row,"notificationMarkOneRead");
            tryVerify(() => mark.visible);
            const old = row.historyReadTarget;
            row.activationBlocked = true;
            verify(!row.markHistoryRead(old));
            row.activationBlocked = false;
            const replacement = root.note(1);
            notificationCenter.list = [replacement];
            row.note = replacement;
            tryVerify(() => mark.visible);
            verify(!row.markHistoryRead(old));
            verify(notificationCenter.readOrder[1] === undefined);
            notificationCenter.readOrder = null;
            tryCompare(mark,"visible",false);
        }
        function test_copy_is_history_only_and_does_not_override_swipe_or_empty_content() {
            const value = root.note(94);
            notificationCenter.list = [value];
            const popup = makeCard({floating: true, historyCopyEnabled: true, note: value});
            verify(!findChild(popup, "notificationCopyText").visible);
            verify(!popup.copyContents());
            const row = makeCard({historyCopyEnabled: true, note: value});
            row.activationBlocked = true;
            verify(!row.copyContents());
            row.activationBlocked = false;
            row.dismissing = true;
            verify(!row.copyContents());
            row.dismissing = false;
            notificationCenter.list = [];
            verify(!row.copyContents());
            const empty = root.note(95);
            empty.summary = "";
            empty.body = " ";
            notificationCenter.list = [empty];
            row.note = empty;
            verify(!findChild(row, "notificationCopyText").visible);
            verify(!row.copyContents());
            compare(Quickshell.clipboardText, "");
        }
        function test_actions_and_close_have_large_touch_targets() {
            const card = makeCard();
            const close = findChild(card, "notificationClose");
            const action = findChild(card, "notificationAction");
            verify(close.width >= 48 && close.height >= 48);
            verify(action.width >= 48 && action.height >= 48);
            mouseClick(action);
            compare(root.actionCalls, 1);
            compare(root.defaultCalls, 0);
            mouseClick(close);
            tryCompare(closeRequested, "count", 1);
            compare(root.defaultCalls, 0);
        }

        function test_actions_wrap_on_narrow_cards() {
            const value = root.note(1);
            value.actions = Array.from({length: 5}, (_, index) => ({
                identifier: "action-" + index, text: "추가 작업 " + index, invoke: () => {}
            }));
            const card = makeCard({width: 280, note: value});
            const flow = findChild(card, "notificationActions");
            const buttons = flow.children.filter(child => child.objectName === "notificationAction");
            compare(buttons.length, 5);
            for (const button of buttons) {
                verify(button.width >= 48 && button.height >= 48);
                verify(button.x + button.width <= flow.width + 1);
            }
            verify(buttons[4].y > buttons[0].y, "many actions wrap instead of shrinking targets");
        }

        function test_disabling_swipes_preserves_buttons_and_touch_timeout_pause() {
            notificationTheme.touchGesturesEnabled = false;
            const card = makeCard({floating: true});
            horizontalDrag(card, 90, 270);
            compare(swiped.count, 0);
            compare(root.defaultCalls, 0);
            mouseClick(findChild(card, "notificationAction"));
            compare(root.actionCalls, 1);
            const seq = touchEvent(card);
            seq.press(0, card, 100, 36).commit();
            tryCompare(card, "interacting", true);
            compare(findChild(card, "notificationExpiry").running, false);
            seq.release(0, card, 100, 36).commit();
        }

        function test_popup_expiry_waits_for_touch_and_restarts_after_release() {
            const card = makeCard({floating: true});
            const timer = findChild(card, "notificationExpiry");
            tryCompare(timer, "running", true, 1000, "the reading window starts after arrival");
            timer.interval = 120;
            const seq = touchEvent(card);
            seq.press(0, card, 100, 36).commit();
            tryCompare(card, "interacting", true);
            compare(timer.running, false);
            wait(250);
            compare(expired.count, 0);
            seq.release(0, card, 100, 36).commit();
            tryCompare(card, "interacting", false);
            tryCompare(expired, "count", 1, 1000);
        }

        function test_reading_seal_and_expiry_gate_follow_visibility_and_user_pause() {
            const value = root.note(77);
            value.expireTimeout = 10000;
            const card = makeCard({floating:true,note:value});
            card.finishEntrance();
            const seal = findChild(card, "notificationReadingSeal");
            const timer = findChild(card, "notificationExpiry");
            const surface = findChild(card, "notificationSurface");
            verify(seal && timer && surface);
            tryCompare(card, "popupReadingState", "reading");
            verify(timer.running && !seal.visible);
            card.expiryPaused = true;
            compare(card.popupReadingState,"held");
            verify(seal.visible && seal.held && !timer.running);
            verify(surface.Accessible.description.includes("일시 정지"));
            verify(!card.requestAutomaticExpiry());
            compare(expired.count,0);
            card.expiryPaused = false;
            tryCompare(timer,"running",true);
            card.visible = false;
            compare(card.popupReadingState,"inactive");
            verify(!timer.running && !card.requestAutomaticExpiry());
            card.visible = true;
            tryCompare(timer,"running",true);
            timer.interval = 0;
            compare(card.popupReadingState,"manual");
            verify(seal.visible && seal.manual && !timer.running);
            verify(surface.Accessible.description.includes("자동으로 닫히지"));
            verify(!card.requestAutomaticExpiry());
            card.floating = false;
            compare(card.popupReadingState,"inactive");
            verify(!seal.visible && !card.requestAutomaticExpiry());
        }
        function test_replacement_interrupts_only_automatic_departure() {
            notificationTheme.fades = true;
            notificationTheme.motionOverrides = ({exitStyle: "shrink"});
            const value = root.note(63);
            value.expireTimeout = 0;
            notificationCenter.arrivalOrder = ({63: 1});
            const card = makeCard({floating: true, note: value});
            card.finishEntrance();
            card.expirePopup();
            tryVerify(() => card.dismissalScale < 1 && card.dismissing);
            const scale = card.dismissalScale;
            const offset = card.restingOffset;
            const opacity = card.dismissalOpacity;
            notificationCenter.arrivalOrder = ({63: 2});
            compare(card.dismissing, false);
            fuzzyCompare(card.dismissalScale, scale, 0.001);
            fuzzyCompare(card.restingOffset, offset, 0.001);
            fuzzyCompare(card.dismissalOpacity, opacity, 0.001);
            tryCompare(card, "dismissalScale", 1, 2000);
            tryCompare(card, "dismissalOpacity", 1, 2000);
            tryCompare(card, "returning", false, 2000);
            compare(expired.count, 0, "the old automatic exit is not delivered");
            compare(findChild(card, "notificationExpiry").running, false, "never-expire stays disabled");
            card.dismissWithSwipe(1);
            notificationCenter.arrivalOrder = ({63: 3});
            compare(card.dismissing, true, "an explicit dismissal is not reversed");
            tryCompare(swiped, "count", 1, 2000);
            compare(expired.count, 0);
        }
        function test_popup_expiry_does_not_race_return_writer() {
            const value = root.note(61);
            value.expireTimeout = 0;
            const card = makeCard({floating: true, note: value});
            card.finishEntrance();
            card.restingOffset = 60;
            card.returnToRest(-100);
            verify(card.returning);
            wait(30);
            verify(card.returning);
            const held = card.restingOffset;
            card.expirePopup();
            verify(card.dismissing && !card.returning);
            fuzzyCompare(card.restingOffset, held, 0.001);
            tryCompare(expired, "count", 1, 2000);
            compare(swiped.count, 0);
            compare(card.returning, false);
        }
        function test_reading_window_starts_after_return() {
            const value = root.note(62);
            value.expireTimeout = 2000;
            const card = makeCard({floating: true, note: value});
            card.finishEntrance();
            const timer = findChild(card, "notificationExpiry");
            compare(timer.interval, 2000, "the protocol policy clamps short durations");
            // Accelerate only the test clock, not the production policy.
            timer.interval = 120;
            card.restingOffset = 45;
            card.returnToRest(0);
            verify(card.returning);
            compare(timer.running, false);
            wait(100);
            compare(expired.count, 0);
            tryCompare(card, "returning", false, 1000);
            tryCompare(expired, "count", 1, 2000);
        }
        function test_motion_keeps_protocol_timeout_units_data() {
            return [
                {tag: "explicit-never", timeout: 0, interval: 0, running: false},
                {tag: "milliseconds", timeout: 6500, interval: 6500, running: true},
                {tag: "server-default", timeout: -1, interval: 5000, running: true}
            ];
        }
        function test_motion_keeps_protocol_timeout_units(data) {
            const value = root.note(50);
            value.expireTimeout = data.timeout;
            const card = makeCard({floating: true, note: value});
            card.finishEntrance();
            const expiry = findChild(card, "notificationExpiry");
            compare(expiry.interval, data.interval, "motion does not rescale D-Bus milliseconds");
            compare(expiry.running, data.running, "explicit never-expire remains stopped");
            compare(expired.count, 0);
        }

        function test_critical_popup_has_no_automatic_expiry() {
            const value = root.note(1);
            value.urgency = 2;
            const card = makeCard({floating: true, note: value});
            const timer = findChild(card, "notificationExpiry");
            compare(timer.running, false);
        }

        function test_static_swipe_feedback_matches_the_real_release_candidate_data() {
            return [
                {tag: "history", floating: false, transient: false, action: "지우기"},
                {tag: "popup", floating: true, transient: false, action: "보관"},
                {tag: "transient", floating: true, transient: true, action: "닫기"}
            ];
        }
        function test_static_swipe_feedback_matches_the_real_release_candidate(data) {
            notificationTheme.reducedMotion = true;
            const note = root.note(1);
            note.transient = data.transient;
            const card = makeCard({floating: data.floating, note: note});
            const feedback = findChild(card, "notificationStaticSwipeFeedback");
            const label = findChild(card, "notificationStaticSwipeLabel");
            const gesture = findChild(card, "notificationSwipe");
            const visual = findChild(card, "notificationSurface");
            verify(feedback !== null && label !== null && gesture !== null);
            compare(feedback.visible, false);
            compare(card.swipeAction, data.action);
            const initial = Qt.point(visual.x, visual.y);
            const seq = touchEvent(card);
            seq.press(0, card, 80, 34).commit();
            let released = false;
            try {
                seq.move(0, card, 120, 34).commit();
                wait(30);
                seq.move(0, card, 260, 34).commit();
                tryCompare(gesture, "active", true);
                tryCompare(feedback, "visible", true);
                tryCompare(card, "swipeReady", true);
                compare(label.text, "놓아 " + data.action);
                compare(feedback.enabled, false);
                compare(Qt.point(visual.x, visual.y), initial);
                compare(swiped.count, 0);
                // Pull back and wait for flick momentum to expire.
                seq.move(0, card, 100, 34).commit();
                wait(180);
                tryCompare(card, "swipeReady", false);
                compare(label.text, "밀어 " + data.action);
                compare(swiped.count, 0);
                seq.release(0, card, 100, 34).commit();
                released = true;
            } finally {
                if (!released) seq.release(0, card, 100, 34).commit();
            }
            tryCompare(feedback, "visible", false);
            compare(swiped.count, 0);
            compare(root.defaultCalls, 0);
            compare(root.actionCalls, 0);
        }
        function test_reduced_motion_commits_without_exit_slide() {
            notificationTheme.motionEnabled = true;
            notificationTheme.reducedMotion = true;
            notificationTheme.travel = 12;
            const card = makeCard();
            compare(card.moving, false);
            horizontalDrag(card, 260, 70);
            compare(swiped.count, 1, "reduced motion does not wait for positional animation");
            compare(card.dragOffset, 0, "no positional movement in reduced motion");
        }

        function test_popup_move_and_fade_are_independent() {
            const spatial = makeCard({floating: true});
            verify(spatial.arriving);
            compare(spatial.entranceOpacity, 1, "turning fades off does not disable movement");
            verify(spatial.entranceOffset.x !== 0 || spatial.entranceOffset.y !== 0);
            spatial.finishEntrance();
            spatial.destroy();
            notificationTheme.fades = true;
            notificationTheme.reducedMotion = true;
            const faded = makeCard({floating: true});
            compare(faded.entranceOffset.x, 0);
            compare(faded.entranceOffset.y, 0);
            compare(findChild(faded, "notificationSurface").scale, 1);
            tryCompare(faded, "entranceOpacity", 1, 500);
        }

        function test_motion_settings_settle_arrival_and_restart_reading_window() {
            notificationTheme.fades = true;
            const card = makeCard({floating: true});
            const timer = findChild(card, "notificationExpiry");
            verify(card.arriving);
            compare(timer.running, false);
            notificationTheme.motionDessert = "jelly";
            compare(card.arriving, false);
            compare(card.entranceProgress, 1);
            compare(card.entranceOpacity, 1);
            compare(card.entranceOffset.x, 0);
            compare(card.entranceOffset.y, 0);
            compare(timer.running, true);
            wait(400);
            compare(card.entranceOpacity, 1, "stopped groups cannot resume writing opacity");
        }

        function test_touch_interrupts_popup_arrival_at_fixed_input_coordinates() {
            notificationTheme.fades = true;
            const card = makeCard({floating: true});
            const seq = touchEvent(card);
            seq.press(0, card, 90, 36).commit();
            tryCompare(card, "arriving", false);
            compare(card.entranceOffset.x, 0);
            seq.move(0, card, 140, 36).commit();
            wait(30);
            seq.move(0, card, 260, 36).commit();
            wait(30);
            verify(card.dragOffset > 140, "the live pointer is never eased");
            seq.release(0, card, 260, 36).commit();
            tryCompare(swiped, "count", 1);
            compare(root.defaultCalls, 0);
        }

        function test_reflow_has_a_fixed_input_plane_and_stops_when_motion_is_disabled() {
            const card = makeCard();
            const surface = findChild(card, "notificationSurface");
            const originalY = card.y;
            card.y += 80;
            compare(card.y, originalY + 80, "layout reaches its logical target immediately");
            verify(surface.y < 0, "only the painted card eases from the old position");
            notificationTheme.motionEnabled = false;
            compare(surface.y, 0);
            compare(card.stackOffsetY, 0);
            wait(400);
            compare(surface.y, 0, "disabled motion cannot be overwritten by an old reflow");
        }

        function test_changing_recipe_during_dismissal_reports_once() {
            notificationTheme.fades = true;
            const card = makeCard();
            card.dismissWithSwipe(1);
            compare(card.dismissing, true);
            notificationTheme.motionDessert = "caramel";
            compare(swiped.count, 1);
            wait(500);
            compare(swiped.count, 1, "stopping a departure must not deliver a duplicate action");
        }

        function test_automatic_expiry_uses_exit_style_without_dismissing_history() {
            notificationTheme.motionOverrides = ({exitStyle: "shrink"});
            const card = makeCard({floating: true});
            card.finishEntrance();
            card.expirePopup();
            compare(card.dismissing, true);
            compare(card.dismissalReason, "expired");
            tryVerify(() => card.dismissalScale < 1);
            tryCompare(expired, "count", 1);
            compare(swiped.count, 0);
            compare(root.dismissCalls, 0);
        }

        function test_history_vertical_flick_scrolls_without_dismiss_or_activation() {
            notificationCenter.list = [root.note(1), root.note(2), root.note(3), root.note(4), root.note(5)];
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            verify(list.contentHeight > list.height);
            const seq = touchEvent(list);
            seq.press(0, list, 150, 240).commit();
            seq.move(0, list, 153, 190).commit();
            wait(30);
            seq.move(0, list, 155, 90).commit();
            seq.release(0, list, 155, 90).commit();
            tryVerify(() => list.contentY > 40);
            compare(root.dismissCalls, 0);
            compare(root.defaultCalls, 0);
            compare(notificationState.page, "notifications");
            compare(notificationCenter.list.length, 5);
        }

        function test_clear_all_asks_before_removing_history() {
            notificationCenter.list = [root.note(1), root.note(2)];
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const clear = findChild(history, "notificationClearAll");
            verify(clear.visible);
            mouseClick(clear);
            compare(notificationCenter.list.length, 2, "the first tap only asks");
            verify(clear.armed);
            verify(clear.text.indexOf("2개") >= 0);
            mouseClick(clear);
            compare(notificationCenter.list.length, 0, "the second tap clears");
            notificationCenter.list = [root.note(1)];
            tryCompare(clear, "visible", true);
            compare(clear.armed, false, "the question does not carry over");
            mouseClick(clear);
            tryCompare(clear, "armed", false, 5000, "an unanswered question expires");
            compare(notificationCenter.list.length, 1);
        }
        function test_clear_confirmation_is_cancelled_by_new_or_replaced_notifications() {
            const first = root.note(1);
            const second = root.note(2);
            notificationCenter.list = [first, second];
            notificationCenter.arrivalOrder = ({1: 1, 2: 2});
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const clear = findChild(history, "notificationClearAll");
            mouseClick(clear);
            verify(clear.armed);
            notificationCenter.list = [root.note(3), first, second];
            notificationCenter.arrivalOrder = ({1: 1, 2: 2, 3: 3});
            tryCompare(clear, "armed", false);
            mouseClick(clear);
            compare(notificationCenter.list.length, 3, "a changed scope needs a fresh confirmation");
            verify(clear.armed);
            notificationCenter.arrivalOrder = ({1: 4, 2: 2, 3: 3});
            tryCompare(clear, "armed", false, 1000);
            mouseClick(clear);
            verify(clear.armed);
            clear.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            compare(clear.armed, false);
            compare(notificationCenter.list.length, 3);
            mouseClick(clear);
            mouseClick(clear);
            compare(notificationCenter.list.length, 0);
            compare(root.dismissCalls, 3);
            compare(root.clearAllCalls, 0);
        }
        function test_filtered_clear_ignores_unrelated_arrival_but_never_clears_it() {
            const first = root.note(1);
            const other = root.note(2);
            other.appName = "메일";
            notificationCenter.list = [first, other];
            notificationCenter.arrivalOrder = ({1: 1, 2: 2});
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            mouseClick(findChild(history, "notificationFilter_알림 테스트"));
            const clear = findChild(history, "notificationClearAll");
            mouseClick(clear);
            verify(clear.armed);
            const newOther = root.note(3);
            newOther.appName = "메일";
            notificationCenter.list = [newOther, first, other];
            notificationCenter.arrivalOrder = ({1: 1, 2: 2, 3: 3});
            verify(clear.armed, "the confirmed app's scope has not changed");
            mouseClick(clear);
            compare(root.dismissCalls, 1);
            compare(notificationCenter.list.map(item => item.id), [3, 2]);
        }
        function test_filters_count_apps_and_keep_surviving_cards() {
            const first = root.note(1);
            const other = root.note(2);
            other.appName = " ";
            other.summary = "<b>메일</b>";
            const second = root.note(3);
            notificationCenter.list = [first, other, second];
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            const all = findChild(history, "notificationFilterAll");
            const mail = findChild(history, "notificationFilter_메일");
            const app = findChild(history, "notificationFilter_알림 테스트");
            compare(all.text, "전체 (3)");
            compare(mail.text, "메일 (1)");
            compare(app.text, "알림 테스트 (2)");
            verify(all.accent);
            for (const chip of [all, mail, app]) verify(chip.width >= 48 && chip.height >= 48);

            const kept = list.itemAtIndex(0);
            verify(kept !== null);
            kept.restingOffset = 25;
            mouseClick(app);
            list.forceLayout();
            verify(app.accent);
            compare(list.count, 2);
            compare(list.itemAtIndex(0), kept);
            compare(kept.restingOffset, 25);
            compare(list.itemAtIndex(1).note.id, 3);

            notificationCenter.list = [other, first, second, root.note(4)];
            list.forceLayout();
            compare(app.text, "알림 테스트 (3)");
            compare(list.count, 3);
            compare(list.itemAtIndex(0), kept);
            mouseClick(all);
            list.forceLayout();
            verify(all.accent);
            compare(list.count, 4);
            compare(list.itemAtIndex(1), kept);
        }
        function test_empty_mascot_distinguishes_quiet_search_and_read_scope() {
            notificationTheme.reducedMotion = true;
            const history = createTemporaryObject(historyComponent, root, {width: 400, height: 680});
            verify(history !== null);
            const mascot = findChild(history, "notificationEmptyMascot");
            const list = findChild(history, "notificationHistory");
            verify(mascot !== null && list !== null);
            tryCompare(mascot, "mood", "sleep");
            const first = root.note(1);
            first.appName = "메일";
            first.summary = "회의";
            notificationCenter.arrivalOrder = ({1: 1});
            notificationCenter.readOrder = ({1: 1});
            notificationCenter.list = [first];
            history.unreadOnly = true;
            tryCompare(list, "count", 0);
            tryCompare(mascot, "mood", "relieved");
            verify(!mascot.celebrating);
            history.openSearch();
            const field = findChild(history, "notificationSearch");
            field.text = "없음";
            tryCompare(mascot, "mood", "curious");
            history.closeSearch();
            tryCompare(mascot, "mood", "relieved");
            notificationCenter.list = [];
            tryCompare(mascot, "mood", "sleep");
            compare(root.dismissCalls, 0);
            compare(root.clearAllCalls, 0);
        }
        function test_search_composes_with_app_filter_and_preserves_matching_card() {
            const first = root.note(1);
            first.summary = "회의 보고서";
            first.body = "첨부 ＰＤＦ";
            const second = root.note(2);
            second.appName = "메일";
            second.summary = "회의 보고서";
            second.body = "첨부 PDF";
            const third = root.note(3);
            third.summary = "다른 소식";
            notificationCenter.list = [first, second, third];
            const history = createTemporaryObject(historyComponent, root, {width: 280, height: 480});
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            const toggle = findChild(history, "notificationSearchToggle");
            const field = findChild(history, "notificationSearch");
            const clearSearch = findChild(history, "notificationClearSearch");
            const clearAll = findChild(history, "notificationClearAll");
            const count = findChild(history, "notificationSearchCount");
            const app = findChild(history, "notificationFilter_알림 테스트");
            mouseClick(clearAll);
            verify(clearAll.armed);
            mouseClick(toggle);
            verify(!clearAll.armed && !clearAll.visible);
            tryVerify(() => field.activeFocus);
            verify(field.height >= 48 && clearSearch.width >= 48 && clearSearch.height >= 48);
            list.forceLayout();
            const kept = list.itemAtIndex(0);
            verify(kept !== null);
            field.text = "pdf 회의";
            list.forceLayout();
            compare(list.count, 2);
            compare(count.text, "2개");
            compare(list.itemAtIndex(0), kept);
            mouseClick(app);
            list.forceLayout();
            compare(list.count, 1);
            compare(list.itemAtIndex(0), kept);
            field.text = "일치하지 않음";
            tryCompare(list, "count", 0);
            compare(count.text, "0개");
            // The empty result relays the sheet out; click where the button ends up.
            waitForRendering(history);
            mouseClick(clearSearch);
            tryCompare(list, "count", 2);
            verify(app.accent);
            tryVerify(() => field.activeFocus);
            field.text = "회의";
            tryCompare(list, "count", 1);
            keyClick(Qt.Key_Escape);
            compare(field.text, "");
            verify(history.searchOpen);
            verify(app.accent);
            keyClick(Qt.Key_Escape);
            verify(!history.searchOpen);
            tryVerify(() => toggle.activeFocus);
            compare(root.dismissCalls, 0);
            compare(notificationCenter.list.length, 3);
        }

        function test_keyboard_search_navigates_visible_history_without_actions() {
            notificationTheme.motionEnabled = false;
            const first = root.note(1);
            first.summary = "회의 첫 번째";
            const second = root.note(2);
            second.summary = "다른 소식";
            const third = root.note(3);
            third.summary = "회의 두 번째";
            notificationCenter.list = [first, second, third];
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const field = findChild(history, "notificationSearch");
            const list = findChild(history, "notificationHistory");
            const toggle = findChild(history, "notificationSearchToggle");
            const clear = findChild(history, "notificationClearAll");
            mouseClick(clear);
            verify(clear.armed);
            keyClick(Qt.Key_F, Qt.ControlModifier);
            tryVerify(() => field.activeFocus);
            verify(history.searchOpen && !clear.armed);
            field.text = "회의";
            tryCompare(list, "count", 2);
            keyClick(Qt.Key_F, Qt.ControlModifier);
            compare(field.selectedText, "회의");
            keyClick(Qt.Key_Down);
            tryVerify(() => list.itemAtIndex(0).historySurfaceFocused);
            keyClick(Qt.Key_Down);
            tryVerify(() => list.itemAtIndex(1).historySurfaceFocused);
            keyClick(Qt.Key_Up);
            tryVerify(() => list.itemAtIndex(0).historySurfaceFocused);
            keyClick(Qt.Key_Up);
            tryVerify(() => field.activeFocus);
            field.text = "no-such-result";
            tryCompare(list, "count", 0);
            keyClick(Qt.Key_Down);
            verify(field.activeFocus);
            keyClick(Qt.Key_Escape);
            keyClick(Qt.Key_Escape);
            tryVerify(() => toggle.activeFocus);
            verify(!history.searchOpen);
            compare(root.defaultCalls, 0);
            compare(root.dismissCalls, 0);
            compare(notificationCenter.list.length, 3);
        }

        function test_keyboard_focus_survives_insert_and_returns_on_removal() {
            notificationTheme.motionEnabled = false;
            const first = root.note(1);
            const second = root.note(2);
            const third = root.note(3);
            notificationCenter.list = [first, second];
            const history = createTemporaryObject(historyComponent, root, {height:480});
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            const field = findChild(history, "notificationSearch");
            const toggle = findChild(history, "notificationSearchToggle");
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_F, Qt.ControlModifier);
            tryVerify(() => field.activeFocus);
            keyClick(Qt.Key_Down);
            tryVerify(() => list.itemAtIndex(0) && list.itemAtIndex(0).historySurfaceFocused);
            const kept = list.itemAtIndex(0);
            notificationCenter.list = [third, first, second];
            tryCompare(list, "count", 3);
            list.forceLayout();
            compare(list.itemAtIndex(1), kept);
            verify(kept.historySurfaceFocused);
            verify(!history.stepHistoryRow(0, "1", 1), "stale index must not navigate");
            keyClick(Qt.Key_Down);
            tryVerify(() => list.itemAtIndex(2) && list.itemAtIndex(2).historySurfaceFocused);
            notificationCenter.list = [third, first];
            tryCompare(list, "count", 2);
            tryVerify(() => field.activeFocus);
            keyClick(Qt.Key_Down);
            tryVerify(() => list.itemAtIndex(0) && list.itemAtIndex(0).historySurfaceFocused);
            history.closeSearch();
            tryVerify(() => toggle.activeFocus);
            notificationCenter.arrivalOrder = ({1:2,3:3});
            notificationCenter.readOrder = ({});
            history.unreadOnly = true;
            list.forceLayout();
            verify(history.focusHistoryRow(0));
            notificationCenter.readOrder = ({3:3});
            tryCompare(list, "count", 1);
            tryVerify(() => findChild(history, "notificationUnreadToggle").activeFocus);
            history.unreadOnly = false;
            list.forceLayout();
            verify(history.focusHistoryRow(0));
            notificationCenter.list = [first];
            tryCompare(list, "count", 1);
            tryVerify(() => toggle.activeFocus);
            compare(root.defaultCalls, 0);
            compare(root.dismissCalls, 0);
        }

        function test_search_and_empty_state_use_shared_motion_and_preserve_rows() {
            notificationTheme.fades = true;
            notificationCenter.list = [root.note(1), root.note(2)];
            const history = createTemporaryObject(historyComponent, root, {height: 480});
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            list.forceLayout();
            const kept = list.itemAtIndex(0);
            verify(kept !== null);
            const search = findChild(history, "notificationSearchTransition");
            const slot = findChild(history, "notificationSearchSlot");
            const field = findChild(history, "notificationSearch");
            const empty = findChild(history, "notificationEmptyTransition");
            const layer = findChild(history, "notificationEmptyLayer");
            history.openSearch();
            verify(slot.visible && slot.enabled);
            verify(search.running);
            tryVerify(() => field.activeFocus);
            history.closeSearch();
            verify(!slot.enabled);
            history.openSearch();
            verify(slot.enabled);
            compare(list.itemAtIndex(0), kept);
            tryCompare(search, "running", false, 2000);
            field.text = "일치하지 않는 검색어";
            tryCompare(list, "count", 0);
            verify(layer.visible);
            tryCompare(empty, "running", false, 2000);
            field.text = "";
            tryCompare(list, "count", 2);
            notificationTheme.reducedMotion = true;
            tryCompare(empty, "running", false);
            verify(!layer.visible);
            compare(search.poseScale, 1);
            compare(search.poseY, 0);
            history.closeSearch();
            verify(!slot.visible && !slot.enabled);
            compare(root.dismissCalls, 0);
        }

        function test_search_cache_refreshes_same_notification_object() {
            const a = root.note(1), b = root.note(2);
            a.body = "기존 고유 내용";
            b.body = "보존된 본문";
            notificationCenter.list = [a, b];
            const history = createTemporaryObject(historyComponent, root, {height: 480});
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            const field = findChild(history, "notificationSearch");
            mouseClick(findChild(history, "notificationSearchToggle"));
            field.text = "기존 고유";
            tryCompare(list, "count", 1);
            a.body = "교체된 본문";
            notificationCenter.list = [a, b];
            tryCompare(list, "count", 0);
            field.text = "교체된 본문";
            tryCompare(list, "count", 1);
            mouseClick(findChild(history, "notificationSearchToggle"));
            tryCompare(list, "count", 2);
            mouseClick(findChild(history, "notificationSearchToggle"));
            field.text = "기존 고유";
            tryCompare(list, "count", 0);
            field.text = "보존된 본문";
            tryCompare(list, "count", 1);
        }

        function test_search_refreshes_after_history_replacement_and_keeps_search_local() {
            const first = root.note(1);
            first.body = "이전 내용";
            notificationCenter.list = [first];
            const history = createTemporaryObject(historyComponent, root, {height: 480});
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            mouseClick(findChild(history, "notificationSearchToggle"));
            const field = findChild(history, "notificationSearch");
            field.text = "이전";
            tryCompare(list, "count", 1);
            const replacement = root.note(1);
            replacement.body = "새 내용";
            notificationCenter.list = [replacement];
            tryCompare(list, "count", 0);
            field.text = "새 내용";
            tryCompare(list, "count", 1);
            list.forceLayout();
            compare(list.itemAtIndex(0).note, replacement);
            const another = createTemporaryObject(historyComponent, root, {height: 480});
            verify(another !== null);
            verify(!another.searchOpen);
            compare(findChild(another, "notificationSearch").text, "");
            compare(root.dismissCalls, 0);
        }

        function test_bulk_clear_retires_when_dismissal_enters_search() {
            const first=root.note(1), second=root.note(2);
            notificationCenter.list=[first,second];
            const history=createTemporaryObject(historyComponent,root);
            verify(history!==null);
            waitForRendering(history);
            first.dismiss=function() {
                root.dismissCalls++;
                notificationCenter.list=[second];
                history.openSearch();
            };
            const clear=findChild(history,"notificationClearAll");
            mouseClick(clear);
            verify(clear.armed);
            mouseClick(clear);
            compare(root.dismissCalls,1);
            verify(history.searchOpen);
            compare(notificationCenter.list.map(item=>item.id),[2]);
        }
        function test_clear_confirmation_reset_cannot_dispatch_to_retired_scope() {
            notificationCenter.list=[root.note(1),root.note(2)];
            const history=createTemporaryObject(historyComponent,root);
            verify(history!==null);
            waitForRendering(history);
            const clear=findChild(history,"notificationClearAll");
            mouseClick(clear);
            verify(clear.armed);
            let changed=false;
            const retire=()=>{
                if (!clear.armed && !changed) {
                    changed=true;
                    history.searchOpen=true;
                    history.searchOpen=false;
                }
            };
            clear.armedChanged.connect(retire);
            try {
                mouseClick(clear);
                verify(changed);
                compare(root.dismissCalls,0);
                compare(notificationCenter.list.length,2);
            } finally { clear.armedChanged.disconnect(retire); }
            mouseClick(clear);
            verify(clear.armed);
            mouseClick(clear);
            compare(root.dismissCalls,2);
        }
        function test_app_clear_disarms_on_filter_change_and_only_dismisses_the_selected_app() {
            const mail = root.note(2);
            mail.appName = "메일";
            notificationCenter.list = [root.note(1), mail, root.note(3)];
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const all = findChild(history, "notificationFilterAll");
            const app = findChild(history, "notificationFilter_알림 테스트");
            const clear = findChild(history, "notificationClearAll");
            mouseClick(clear);
            verify(clear.armed);
            mouseClick(app);
            verify(!clear.armed, "confirmation only applies to the scope where it was armed");
            compare(clear.text, "이 앱 2개 지우기");
            mouseClick(clear);
            verify(clear.armed);
            compare(clear.text, "이 앱 2개 지우기 · 한 번 더");
            compare(notificationCenter.list.length, 3);
            mouseClick(clear);
            compare(root.dismissCalls, 2);
            compare(root.clearAllCalls, 0);
            compare(notificationCenter.list.map(item => item.id), [2]);
            verify(all.accent, "the vanished app filter falls back to all");
            verify(!findChild(history, "notificationFilters").visible);
            verify(!clear.armed);
            compare(clear.text, "모두 지우기");
            mouseClick(clear);
            mouseClick(clear);
            compare(root.clearAllCalls, 0, "bulk clear never touches hidden transient popups");
            compare(root.dismissCalls, 3);
            compare(notificationCenter.list.length, 0);
        }
        function test_filter_chips_scroll_to_keyboard_focus_and_fall_back_after_swipe() {
            const apps = ["Alpha Calendar", "Bravo Messenger", "Charlie Mail", "Delta Browser"];
            notificationCenter.list = apps.map((name, index) => {
                const item = root.note(index + 1);
                item.appName = name;
                return item;
            });
            const history = createTemporaryObject(historyComponent, root, {width: 260});
            verify(history !== null);
            waitForRendering(history);
            const bar = findChild(history, "notificationFilters");
            const all = findChild(history, "notificationFilterAll");
            const last = findChild(history, "notificationFilter_Delta Browser");
            const list = findChild(history, "notificationHistory");
            const clear = findChild(history, "notificationClearAll");
            verify(bar.contentWidth > bar.width);
            mouseWheel(bar, 100, 24, 0, -120);
            verify(bar.contentX > 0, "a desktop wheel scrolls the chip bar");
            bar.contentX = 0;
            mouseClick(all);
            const finger = touchEvent(bar);
            finger.press(0, bar, 215, 24).commit();
            for (const x of [185, 155, 115, 75]) {
                finger.move(0, bar, x, 24).commit();
                wait(20);
            }
            finger.release(0, bar, 75, 24).commit();
            verify(bar.contentX > 0, "a touch drag scrolls the chip bar");
            verify(all.accent, "dragging across chips does not select one");
            bar.cancelFlick();
            all.forceActiveFocus(Qt.TabFocusReason);
            for (const app of apps) {
                keyClick(Qt.Key_Tab);
                verify(findChild(history, "notificationFilter_" + app).activeFocus);
            }
            const point = last.mapToItem(bar, 0, 0);
            verify(point.x >= 0 && point.x + last.width <= bar.width + 1);
            keyClick(Qt.Key_Return);
            list.forceLayout();
            compare(list.count, 1);
            compare(list.itemAtIndex(0).note.id, 4);
            mouseClick(clear);
            verify(clear.armed);
            horizontalDrag(list.itemAtIndex(0), 220, 40);
            tryCompare(root, "dismissCalls", 1);
            tryCompare(list, "count", 3);
            verify(all.accent);
            verify(!clear.armed, "fallback also cancels an armed app clear");
        }
        function test_history_horizontal_swipe_dismisses_only_its_note() {
            notificationCenter.list = [root.note(1), root.note(2), root.note(3)];
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            const first = list.itemAtIndex(0);
            verify(first !== null);
            horizontalDrag(first, 260, 60);
            tryCompare(root, "dismissCalls", 1);
            compare(notificationCenter.list.length, 2);
            compare(notificationCenter.list[0].id, 2);
            compare(root.defaultCalls, 0);
            compare(notificationState.page, "notifications");
        }

        // C3: a change to the list must not rebuild the other cards or scroll to the top.
        function test_history_keeps_cards_and_scroll_when_list_changes() {
            notificationCenter.list = Array.from({length: 20}, (_, index) => root.note(index + 1));
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            list.positionViewAtEnd();
            list.forceLayout();
            const bottom = list.contentY;
            verify(bottom > 300);
            const kept = list.itemAtIndex(18);
            verify(kept !== null);
            kept.restingOffset = 30;
            notificationCenter.list = notificationCenter.list.slice(0, 19);
            // ListView applies model changes in its next polish, which wait(0)
            // does not always reach (the first run of a cold suite often missed it).
            list.forceLayout();
            compare(list.count, 19);
            compare(list.itemAtIndex(18), kept, "the neighbour keeps its delegate");
            compare(kept.restingOffset, 30, "and its gesture state");
            verify(list.contentY > bottom - kept.height - 40, "the view stays near the bottom");
            // A new arrival at the top neither rebuilds nor jumps the scrolled view.
            const shownAt = kept.y - list.contentY;
            notificationCenter.list = [root.note(99)].concat(notificationCenter.list);
            list.forceLayout();
            compare(list.count, 20);
            compare(list.itemAtIndex(19), kept);
            compare(kept.y - list.contentY, shownAt, "the card being read stays where it is");
        }
        // C16: a tap on a notification that opens nothing leaves the sheet open.
        function test_history_tap_without_default_action_keeps_the_sheet() {
            const plain = root.note(1);
            plain.actions = [];
            notificationCenter.list = [plain, root.note(2)];
            const history = createTemporaryObject(historyComponent, root);
            verify(history !== null);
            waitForRendering(history);
            const list = findChild(history, "notificationHistory");
            list.forceLayout();
            const first = list.itemAtIndex(0);
            compare(first.hasDefaultAction, false);
            mouseClick(first, 150, 30);
            compare(notificationState.page, "notifications", "nothing opened, so the sheet stays");
            compare(root.dismissCalls, 0);
            const second = list.itemAtIndex(1);
            compare(second.hasDefaultAction, true);
            mouseClick(second, 150, 30);
            compare(root.defaultCalls, 1);
            compare(notificationState.page, "", "the app opened, so the sheet closes");
            notificationState.page = "notifications";
        }
        // C32: a transient popup is never kept in the history, so its swipe says "닫기".
        // Keyboard users dismiss the focused card without tabbing to its close button.
        function test_delete_key_dismisses_focused_card_without_activation() {
            const card = makeCard({floating: true});
            card.finishEntrance();
            const surface = findChild(card, "notificationSurface");
            surface.forceActiveFocus();
            verify(surface.activeFocus);
            verify(surface.Accessible.description.indexOf("Delete") >= 0);
            keyClick(Qt.Key_Delete, Qt.ControlModifier);
            compare(closeRequested.count, 0);
            verify(!card.dismissing);
            keyClick(Qt.Key_Delete);
            verify(card.dismissing && card.dismissalReason === "close");
            tryCompare(closeRequested, "count", 1);
            compare(root.defaultCalls, 0);
            keyClick(Qt.Key_Delete);
            compare(closeRequested.count, 1);
        }
        function test_popup_keyboard_activation_rejects_modified_and_hidden_surface() {
            const card = makeCard({floating:true});
            card.finishEntrance();
            const surface = findChild(card,"notificationSurface");
            surface.forceActiveFocus();
            keyClick(Qt.Key_Return, Qt.ControlModifier);
            compare(root.defaultCalls,0);
            keyClick(Qt.Key_Return);
            compare(root.defaultCalls,1);
            card.visible = false;
            card.activate();
            card.requestClose();
            compare(root.defaultCalls,1);
            compare(closeRequested.count,0);
        }
        function test_transient_popup_swipe_says_close() {
            const kept = makeCard({floating: true});
            compare(findChild(kept, "swipeHint").text, "보관");
            const passing = root.note(3);
            passing.transient = true;
            const card = makeCard({floating: true, note: passing});
            compare(findChild(card, "swipeHint").text, "닫기");
            const listed = makeCard({floating: false});
            compare(findChild(listed, "swipeHint").text, "지우기");
        }
        // C13: a touch-synthesized hover must not hold the reading time forever.
        function test_only_a_real_pointer_pauses_reading_time() {
            const card = makeCard({floating: true});
            const hover = findChild(card, "notificationHover");
            verify(hover !== null);
            compare(hover.acceptedDevices & PointerDevice.TouchScreen, 0);
            verify(hover.acceptedDevices & PointerDevice.Mouse);
        }
    }
}
