// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell

Item {
    id: root
    width: 600
    height: 400
    EverydayTheme { id: sampleTheme }
    Component { id: extrasComponent; Shell.SessionExtras {} }
    Component { id: cardComponent; Shell.SessionExtrasCard { theme: sampleTheme; width: 500 } }
    QtObject { id: first }
    QtObject { id: second }
    TestCase {
        name: "SessionExtras"
        when: windowShown
        property var extras
        property var card: null
        function init() {
            failOnWarning(/.*/);
            extras = createTemporaryObject(extrasComponent, root);
            verify(extras !== null);
            Quickshell.clipboardText = "";
        }
        function cleanup() {
            if (card) {
                card.destroy();
                tryCompare(extras, "powerVisible", false);
                card = null;
            }
        }
        function process(name) {
            const result = findChild(extras, name);
            verify(result !== null, name);
            return result;
        }
        function send(worker, payload) { worker.stdout.read(JSON.stringify(payload)); }
        function stop(worker) {
            worker.running = false;
            worker.exited(0, 0);
        }
        function test_clipboard_opt_in_delete_and_ignore_late_copies() {
            const watcher = process("clipboardWatcher");
            send(watcher, {text: "private"});
            compare(extras.history.length, 0);
            extras.setRecording(true);
            compare(watcher.running, true);
            send(watcher, {ready: true});
            send(watcher, {text: "첫째"});
            send(watcher, {text: "둘째"});
            send(watcher, {text: "첫째"});
            compare(extras.history.length, 2);
            compare(extras.history[0], "첫째");
            extras.copy("둘째");
            compare(Quickshell.clipboardText, "둘째");
            extras.forgetText("둘째");
            compare(extras.history.length, 1);
            extras.togglePin("첫째");
            compare(extras.pinnedHistory.length, 1);
            send(watcher, {text: "recent"});
            extras.setRecording(false);
            send(watcher, {text: "late"});
            compare(extras.history.length, 0);
            compare(extras.pinnedHistory.length, 0);
            compare(watcher.sentSignals[0], 15);
            stop(watcher);
            compare(extras.recordingReady, false);
        }
        function test_clipboard_session_boundary_stops_and_clears_without_auto_restart() {
            card = cardComponent.createObject(root, {extras: extras});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            const toggle = findChild(card, "clipboardRecordingToggle");
            extras.recordingAllowed = false;
            verify(!toggle.enabled);
            verify(!extras.setRecording(true));
            verify(!watcher.running);
            extras.recordingAllowed = true;
            verify(toggle.enabled);
            verify(extras.setRecording(true));
            send(watcher, {ready:true});
            send(watcher, {text:"private pinned"});
            extras.togglePin("private pinned");
            send(watcher, {text:"private recent"});
            extras.automaticPaste = true;
            findChild(card, "clipboardHistorySearch").text = "private";
            card.togglePreview("private recent");
            Quickshell.clipboardText = "current selection";
            extras.recordingAllowed = false;
            verify(!extras.recording && !extras.recordingReady && !extras.automaticPaste);
            compare(extras.history.length, 0);
            compare(extras.pinnedHistory.length, 0);
            compare(card.previewValue, "");
            compare(findChild(card,"clipboardHistorySearch").text, "");
            verify(extras.clipboardMessage.includes("세션"));
            compare(Quickshell.clipboardText, "current selection");
            verify(!extras.copy("private pinned"));
            send(watcher, {ready:true});
            send(watcher, {text:"late"});
            compare(extras.history.length,0);
            stop(watcher);
            verify(!toggle.enabled);
            extras.recordingAllowed = true;
            verify(toggle.enabled);
            verify(!extras.recording && !watcher.running);
            verify(extras.setRecording(true));
            extras.recordingAllowed = false;
            verify(!extras.recording && !extras.recordingReady);
            send(watcher, {ready:true});
            compare(extras.history.length,0);
            stop(watcher);
        }
        function test_clipboard_revocation_during_command_publication() {
            const watcher = process("clipboardWatcher");
            extras.recordingMinutes = 15;
            function revoke() {
                extras.recordingAllowed = false;
                extras.recordingAllowed = true;
            }
            watcher.commandChanged.connect(revoke);
            verify(!extras.setRecording(true));
            watcher.commandChanged.disconnect(revoke);
            verify(!watcher.running);
            verify(!extras.recording && !extras.recordingReady && !extras.recordingStopping);
            compare(extras.recordingDeadline, 0);
            compare(extras.history.length, 0);
            verify(extras.clipboardMessage.includes("세션"));
            verify(extras.setRecording(true));
            send(watcher, {ready:true});
            send(watcher, {text:"fresh"});
            compare(extras.history, ["fresh"]);
            extras.setRecording(false);
            stop(watcher);
        }
        function test_clipboard_start_failure_without_exit_is_recoverable() {
            const watcher = process("clipboardWatcher");
            verify(extras.setRecording(true));
            watcher.running = false;
            tryCompare(extras, "recording", false);
            verify(!extras.recordingReady && !extras.recordingStopping);
            compare(extras.recordingDeadline, 0);
            verify(extras.setRecording(true));
            send(watcher, {ready:true});
            extras.setRecording(false);
            stop(watcher);
        }
        function test_clipboard_restart_waits_for_previous_exit() {
            card = cardComponent.createObject(root, {extras: extras});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            const toggle = findChild(card, "clipboardRecordingToggle");
            verify(extras.setRecording(true));
            verify(!extras.setRecording(true));
            send(watcher, {ready: true});
            send(watcher, {text: "private old session"});
            extras.togglePin("private old session");
            extras.automaticPaste = true;
            Quickshell.clipboardText = "live selection";
            verify(extras.setRecording(false));
            verify(extras.recordingStopping && !extras.recording && !extras.recordingReady);
            verify(!extras.automaticPaste);
            compare(extras.history.length, 0);
            compare(Quickshell.clipboardText, "live selection");
            verify(!toggle.enabled);
            compare(toggle.text, "기록 종료 중…");
            verify(!extras.setRecording(false));
            verify(!extras.setRecording(true));
            compare(watcher.sentSignals, [15]);
            // Process.running may clear before the exit signal.
            watcher.running = false;
            verify(!extras.setRecording(true));
            send(watcher, {ready: true});
            send(watcher, {text: "late old session"});
            compare(extras.history.length, 0);
            verify(!toggle.enabled);
            watcher.exited(0, 0);
            verify(!extras.recordingStopping && toggle.enabled);
            compare(toggle.text, "기록 시작");
            verify(extras.setRecording(true));
            send(watcher, {ready: true});
            send(watcher, {text: "new session"});
            compare(extras.history, ["new session"]);
            verify(extras.setRecording(false));
            stop(watcher);
        }

        function test_clipboard_expiry_clears_history_and_blocks_late_copies() {
            const watcher = process("clipboardWatcher");
            extras.recordingMinutes = 15;
            extras.setRecording(true);
            compare(watcher.command[watcher.command.length - 1], "15");
            verify(extras.recordingDeadline > Date.now());
            send(watcher, {text: "before ready"});
            compare(extras.history.length, 0);
            send(watcher, {ready: true});
            send(watcher, {text: "record"});
            extras.togglePin("record");
            send(watcher, {text: "recent"});
            compare(extras.history.length, 2);
            send(watcher, {expired: true});
            compare(extras.recording, false);
            compare(extras.recordingDeadline, 0);
            compare(extras.history.length, 0);
            compare(extras.pinnedHistory.length, 0);
            send(watcher, {text: "late"});
            compare(extras.history.length, 0);
            stop(watcher);
        }
        function test_unavailable_clipboard_actions_say_why() {
            card = cardComponent.createObject(root, {extras: extras});
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            const clearAll = findChild(card, "clipboardClearHistory");
            verify(!clearAll.enabled);
            compare(clearAll.Accessible.description, "지울 기록이 없습니다.");
            for (let i = 0; i <= extras.pinLimit; ++i) send(watcher, {text: "기록 " + i});
            for (let i = 0; i < extras.pinLimit; ++i) extras.togglePin("기록 " + i);
            verify(clearAll.enabled);
            compare(clearAll.Accessible.description, "");
            const pins = [];
            (function collect(item) {
                if (item.objectName === "clipboardPinEntry") pins.push(item);
                for (let i = 0; i < item.children.length; ++i) collect(item.children[i]);
            })(card);
            const blocked = pins.filter(pin => !pin.enabled);
            compare(blocked.length, 1, "only the unpinned record waits for a free pin");
            compare(blocked[0].Accessible.description,
                    "고정은 " + extras.pinLimit + "개까지 할 수 있습니다. 다른 기록의 고정을 먼저 해제하세요.");
            verify(pins.filter(pin => pin.enabled).every(pin => pin.Accessible.description === ""));
            extras.setRecording(false);
            stop(watcher);
        }
        function test_clipboard_deadline_is_checked_before_copy_or_watcher_event() {
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "old selection"});
            extras.togglePin("old selection");
            Quickshell.clipboardText = "new selection";
            extras.automaticPaste = true;
            // Do not process a timer tick or the helper expiry event first.
            extras.recordingDeadline = Date.now() - 1;
            verify(!extras.copy("old selection"));
            compare(Quickshell.clipboardText, "new selection");
            verify(!extras.recording);
            verify(!extras.recordingReady);
            verify(!extras.automaticPaste);
            compare(extras.history.length, 0);
            verify(extras.clipboardMessage.includes("시간이 지나"));
            compare(watcher.sentSignals[0], 15);
            stop(watcher);

            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "before expiry"});
            extras.recordingDeadline = Date.now() - 1;
            send(watcher, {text: "late watcher text"});
            verify(!extras.recording);
            compare(extras.history.length, 0);
            compare(Quickshell.clipboardText, "new selection");
            stop(watcher);
        }
        function test_clipboard_deadline_is_checked_before_other_history_actions() {
            const watcher = process("clipboardWatcher");
            for (const operation of ["pin", "clear", "forget"]) {
                extras.setRecording(true);
                send(watcher, {ready: true});
                send(watcher, {text: "old selection"});
                extras.recordingDeadline = Date.now() - 1;
                if (operation === "pin") extras.togglePin("old selection");
                else if (operation === "clear") verify(!extras.clearConfirmedHistory(extras.clipboardHistory, false));
                else extras.forgetText("old selection");
                verify(!extras.recording, operation);
                compare(extras.history.length, 0);
                stop(watcher);
            }
            extras.recordingMinutes = 0;
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "manual duration"});
            verify(extras.copy("manual duration"));
            compare(Quickshell.clipboardText, "manual duration");
            verify(extras.recording);
            extras.setRecording(false);
            stop(watcher);
        }
        function test_clipboard_pin_keyboard_clear_and_watcher_exit() {
            card = cardComponent.createObject(root, {extras: extras});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "pin this"});
            const copy = findChild(card, "clipboardCopyEntry");
            verify(copy !== null);
            copy.forceActiveFocus();
            keyClick(Qt.Key_Tab);
            const pin = findChild(card, "clipboardPinEntry");
            verify(pin !== null && pin.activeFocus);
            keyClick(Qt.Key_Space);
            compare(extras.pinnedHistory[0], "pin this");
            tryVerify(() => findChild(card, "clipboardPinEntry").visualFocus);
            keyClick(Qt.Key_Space);
            compare(extras.pinnedHistory.length, 0);
            compare(extras.history[0], "pin this");

            extras.togglePin("pin this");
            send(watcher, {text: "recent"});
            send(watcher, {text: "pin this"});
            compare(extras.history.length, 2);
            compare(extras.history[0], "pin this");
            compare(extras.history[1], "recent");
            const clear = findChild(card, "clipboardClearHistory");
            verify(clear !== null && clear.enabled);
            clear.clicked();
            const confirmation = findChild(card, "clipboardClearConfirmation");
            verify(confirmation.confirming);
            confirmation.accept();
            compare(extras.history.length, 0);
            compare(extras.pinnedHistory.length, 0);
            verify(extras.recordingReady);

            send(watcher, {text: "pin before exit"});
            extras.togglePin("pin before exit");
            send(watcher, {text: "recent before exit"});
            stop(watcher);
            verify(!extras.recording);
            compare(extras.history.length, 0);
            compare(extras.pinnedHistory.length, 0);
        }
        function test_bulk_clear_keeps_pins_and_never_clears_live_clipboard() {
            card = cardComponent.createObject(root, {extras: extras, width: 300});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "saved"});
            extras.togglePin("saved");
            send(watcher, {text: "recent"});
            Quickshell.clipboardText = "current";
            const action = findChild(card, "clipboardClearUnpinned");
            const bar = findChild(card, "clipboardClearConfirmation");
            tryVerify(() => action.width >= 48 && action.height >= 48);
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(bar.confirming);
            verify(bar.cancelButton.activeFocus);
            keyClick(Qt.Key_Escape);
            verify(!bar.confirming);
            compare(extras.history.length, 2);
            verify(action.activeFocus);
            keyClick(Qt.Key_Return);
            bar.confirmButton.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(extras.history.join(","), "saved");
            compare(extras.pinnedHistory.join(","), "saved");
            compare(Quickshell.clipboardText, "current");
            verify(extras.recordingReady);
            verify(!action.enabled);
            verify(findChild(card, "clipboardHistorySearch").activeFocus);
            send(watcher, {text: "new"});
            compare(extras.history.join(","), "saved,new");
            extras.setRecording(false);
            compare(extras.history.length, 0);
            stop(watcher);
        }
        function test_bulk_clear_invalidates_changed_snapshot_and_stop() {
            card = cardComponent.createObject(root, {extras: extras});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "one"});
            send(watcher, {text: "two"});
            const action = findChild(card, "clipboardClearHistory");
            const bar = findChild(card, "clipboardClearConfirmation");
            action.clicked();
            const snapshot = card.clearSnapshot;
            send(watcher, {text: "new"});
            verify(!bar.confirming);
            compare(card.clearSnapshot, null);
            verify(!extras.clearConfirmedHistory(snapshot, false));
            compare(extras.history.length, 3);
            action.clicked();
            extras.togglePin("one");
            verify(!bar.confirming);
            compare(extras.pinnedHistory[0], "one");
            action.clicked();
            extras.setRecording(false);
            verify(!bar.confirming);
            compare(extras.history.length, 0);
            compare(card.clearSnapshot, null);
            stop(watcher);
        }
        function test_clipboard_live_updates_keep_surviving_buttons_and_focus() {
            card = cardComponent.createObject(root, {extras: extras});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "one"});
            const button = findChild(card, "clipboardCopyEntry");
            verify(button !== null);
            button.forceActiveFocus(Qt.TabFocusReason);
            send(watcher, {text: "two"});
            verify(button.activeFocus);
            compare(button.text, "one");
            send(watcher, {text: "one"});
            verify(button.activeFocus);
            compare(findChild(card, "clipboardCopyEntry"), button);
            const search = findChild(card, "clipboardHistorySearch");
            search.text = "one";
            compare(findChild(card, "clipboardCopyEntry"), button);
            verify(button.activeFocus);
            search.text = "";
            verify(button.activeFocus);
            extras.setRecording(false);
            compare(card.visibleHistory.length, 0);
            compare(findChild(card, "clipboardCopyEntry"), null);
            stop(watcher);
        }
        function test_new_clipboard_record_preserves_search_focus_during_cancel() {
            card = cardComponent.createObject(root, {extras: extras});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "one"});
            const action = findChild(card, "clipboardClearHistory");
            const bar = findChild(card, "clipboardClearConfirmation");
            const search = findChild(card, "clipboardHistorySearch");
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(bar.confirming);
            search.forceActiveFocus(Qt.TabFocusReason);
            search.text = "one";
            send(watcher, {text: "new"});
            verify(!bar.confirming);
            verify(search.activeFocus);
            compare(search.text, "one");
            compare(card.clearSnapshot, null);
            bar.accept();
            compare(extras.history.length, 2);
            extras.setRecording(false);
            stop(watcher);
        }
        function test_duplicate_current_copy_keeps_clear_confirmation() {
            card = cardComponent.createObject(root, {extras: extras});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "older"});
            send(watcher, {text: "current"});
            findChild(card, "clipboardClearHistory").clicked();
            const bar = findChild(card, "clipboardClearConfirmation");
            const snapshot = card.clearSnapshot;
            verify(bar.confirming);
            send(watcher, {text: "current"});
            verify(bar.confirming);
            verify(card.clearSnapshot === snapshot);
            send(watcher, {text: "older"});
            verify(!bar.confirming);
            compare(extras.history[0], "older");
            extras.setRecording(false);
            stop(watcher);
        }
        function test_clipboard_full_preview_does_not_copy_and_closes_when_hidden() {
            card = cardComponent.createObject(root, {extras: extras, width: 300});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            const value = "첫 줄\n\t<b>원문</b>\n" + "길게 작성한 기록\n".repeat(40);
            send(watcher, {text: value});
            Quickshell.clipboardText = "현재 클립보드";
            const action = findChild(card, "clipboardPreviewEntry");
            verify(action && action.visible);
            tryVerify(() => action.width >= 48 && action.height >= 48);
            action.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryVerify(() => findChild(card, "clipboardPreviewText") !== null);
            const preview = findChild(card, "clipboardPreviewText");
            compare(preview.text, value);
            compare(preview.textFormat, Text.PlainText);
            compare(Quickshell.clipboardText, "현재 클립보드");
            const viewport = findChild(card, "clipboardPreviewViewport");
            tryVerify(() => viewport.height > 0 && viewport.contentHeight > viewport.height);
            viewport.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_PageDown);
            verify(viewport.contentY > 0);
            keyClick(Qt.Key_Escape);
            tryCompare(card, "previewValue", "");
            verify(action.activeFocus);
            action.clicked();
            compare(card.previewValue, value);
            findChild(card, "clipboardHistorySearch").text = "없는 값";
            tryCompare(card, "previewValue", "");
            tryVerify(() => findChild(card, "clipboardPreviewText") === null);
            findChild(card, "clipboardHistorySearch").text = "";
            findChild(card, "clipboardPreviewEntry").clicked();
            compare(card.previewValue, value);
            extras.forgetText(value);
            tryCompare(card, "previewValue", "");
            send(watcher, {text: value});
            findChild(card, "clipboardPreviewEntry").clicked();
            compare(card.previewValue, value);
            card.visible = false;
            compare(card.previewValue, "");
            card.visible = true;
            findChild(card, "clipboardPreviewEntry").clicked();
            compare(card.previewValue, value);
            extras.recordingDeadline = Date.now() - 1;
            compare(card.previewValue, "");
            // A resumed event loop cannot expose an expired value even before
            // the timer or the helper reports expiry.
            card.togglePreview(value);
            verify(!extras.recording);
            compare(card.previewValue, "");
            compare(extras.history.length, 0);
            compare(Quickshell.clipboardText, "현재 클립보드");
            stop(watcher);
        }
        function test_clipboard_literal_search_and_reset() {
            card = cardComponent.createObject(root, {extras: extras, width: 300});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "Render A"});
            extras.togglePin("Render A");
            send(watcher, {text: "render a"});
            send(watcher, {text: "A Render"});
            const field = findChild(card, "clipboardHistorySearch");
            field.text = "Render A";
            compare(card.visibleHistory.length, 3);
            const mode = findChild(card, "clipboardLiteralSearch");
            tryVerify(() => mode.width >= 48 && mode.height >= 48);
            Quickshell.clipboardText = "current";
            mode.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            verify(mode.Accessible.checked);
            compare(card.visibleHistory.join(","), "Render A");
            compare(card.searchIndex, null);
            compare(Quickshell.clipboardText, "current");
            field.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            verify(!mode.Accessible.checked);
            compare(field.text, "");
            compare(card.visibleHistory.length, 3);
            mode.clicked();
            extras.setRecording(false);
            verify(!card.literalSearch);
            compare(card.visibleHistory.length, 0);
            stop(watcher);
        }
        function test_clipboard_search_index_lifetime_and_updates() {
            card = cardComponent.createObject(root,{extras:extras});
            const watcher=process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher,{ready:true});
            send(watcher,{text:"ＦＯＯ 한글"});
            send(watcher,{text:"foo bar"});
            const search=findChild(card,"clipboardHistorySearch");
            compare(card.searchIndex,null);
            search.text="f";
            verify(card.searchIndex !== null);
            const index=card.searchIndex;
            search.text="foo";
            verify(card.searchIndex === index);
            compare(card.visibleHistory,["foo bar","ＦＯＯ 한글"]);
            search.text="foo bar";
            verify(card.searchIndex === index);
            compare(card.visibleHistory,["foo bar"]);
            extras.togglePin("foo bar");
            verify(card.searchIndex !== index);
            verify(card.searchIndex.pinned[0] === index.recent[0]);
            verify(card.searchIndex.recent[0] === index.recent[1]);
            send(watcher,{text:"new record"});
            verify(card.searchIndex.pinned[0] === index.recent[0]);
            verify(card.searchIndex.recent[1] === index.recent[1]);
            card.pinnedOnly=true;
            compare(card.visibleHistory,["foo bar"]);
            extras.forgetText("foo bar");
            compare(card.visibleHistory.length,0);
            compare(card.searchIndex.pinned.length,0);
            const retained = card.searchIndex.recent[1];
            card.literalSearch=true;
            compare(card.searchIndex,null);
            card.literalSearch=false;
            verify(card.searchIndex.recent[1] !== retained);
            const beforeHide = card.searchIndex.recent[1];
            card.visible=false;
            compare(card.searchIndex,null);
            card.visible=true;
            compare(search.text,"");
            compare(card.searchIndex,null);
            search.text="foo";
            verify(card.searchIndex !== null);
            verify(card.searchIndex.recent[1] !== beforeHide);
            const beforeClear = card.searchIndex.recent[1];
            search.text="";
            compare(card.searchIndex,null);
            search.text="foo";
            verify(card.searchIndex !== null);
            verify(card.searchIndex.recent[1] !== beforeClear);
            extras.setRecording(false);
            compare(card.searchIndex,null);
            compare(card.visibleHistory.length,0);
            compare(search.text,"");
            stop(watcher);
        }
        function test_clipboard_filter_empty_recovery_and_compact_buttons() {
            card = cardComponent.createObject(root, {extras: extras, width: 300,
                stateModel: {pastePrevious: function(value) {}}});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "내일 회의"});
            extras.togglePin("내일 회의");
            send(watcher, {text: "회의\n오늘"});
            extras.automaticPaste = true;
            const search = findChild(card, "clipboardHistorySearch");
            search.text = "오늘 회의";
            compare(card.visibleHistory.length, 1);
            compare(card.visibleHistory[0], "회의\n오늘");
            const pin = findChild(card, "clipboardPinEntry");
            const paste = findChild(card, "clipboardPasteEntry");
            const del = findChild(card, "clipboardDeleteEntry");
            tryVerify(() => [pin,paste,del].every(item => item.width >= 48 && item.height >= 48));
            verify(card.compact);
            verify(del.mapToItem(card, del.width, 0).x <= card.width + 1);
            search.text = "missing";
            compare(card.visibleHistory.length, 0);
            verify(findChild(card, "clipboardEmptyState").visible);
            compare(findChild(card, "clipboardEmptyState").text, "일치하는 기록이 없습니다.");
            // One empty-state message: a second, stale label would hide behind findChild.
            const emptyStates = [];
            (function collect(item) {
                if (item.objectName === "clipboardEmptyState") emptyStates.push(item);
                for (let i = 0; i < item.children.length; ++i) collect(item.children[i]);
            })(card);
            compare(emptyStates.length, 1);
            findChild(card, "clipboardResetFilter").clicked();
            compare(card.visibleHistory.length, 2);
            findChild(card, "clipboardPinnedOnly").clicked();
            compare(card.visibleHistory.length, 1);
            compare(card.visibleHistory[0], "내일 회의");
            extras.setRecording(false);
            verify(!card.pinnedOnly);
            compare(search.text, "");
            stop(watcher);
        }
        function test_compact_history_keeps_copy_and_one_action_group_with_exact_identity() {
            card = cardComponent.createObject(root,{extras:extras,width:300});
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher,{ready:true});
            send(watcher,{text:"first"});
            extras.togglePin("first");
            send(watcher,{text:"second"});
            Quickshell.clipboardText = "current";
            const search = findChild(card,"clipboardHistorySearch");
            const density = findChild(card,"clipboardDensityToggle");
            function row(value) {
                let result = null;
                (function walk(item) {
                    if (item.objectName === "clipboardRecord" && item.entryText === value) result = item;
                    for (const child of item.children) walk(child);
                })(card);
                return result;
            }
            const first = row("first"), second = row("second");
            verify(first && second);
            density.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(card.compactHistory);
            verify(!findChild(first,"clipboardPinEntry").visible);
            verify(!findChild(second,"clipboardPinEntry").visible);
            const a = findChild(first,"clipboardEntryActions");
            const b = findChild(second,"clipboardEntryActions");
            tryVerify(() => [a,b,first.copyButton,second.copyButton].every(button=>button.width>=48 && button.height>=48));
            verify(first.copyButton.text.startsWith("★"));
            a.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(card.actionsValue,"first");
            verify(findChild(first,"clipboardPinEntry").visible);
            findChild(first,"clipboardPreviewEntry").clicked();
            tryCompare(card,"previewValue","first");
            b.clicked();
            compare(card.actionsValue,"second");
            compare(card.previewValue,"");
            verify(!findChild(first,"clipboardPinEntry").visible);
            verify(findChild(second,"clipboardPinEntry").visible);
            compare(Quickshell.clipboardText,"current");
            send(watcher,{text:"new"});
            compare(row("second"),second);
            compare(card.actionsValue,"second");
            search.text = "first";
            compare(card.actionsValue,"");
            search.text = "";
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(first.copyButton,"activeFocus",true);
            keyClick(Qt.Key_Down);
            tryCompare(row("new").copyButton,"activeFocus",true);
            keyClick(Qt.Key_Down);
            tryCompare(row("second").copyButton,"activeFocus",true);
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText,"second");
            keyClick(Qt.Key_Up);
            // The exact value can be promoted by the watcher; navigation
            // always reads the current visible ordering.
            verify(row("new").copyButton.activeFocus || row("first").copyButton.activeFocus);
            card.toggleActions("second");
            extras.setRecording(false);
            compare(card.actionsValue,"");
            compare(card.previewValue,"");
            stop(watcher);
        }
        function test_clipboard_keyboard_delete_restores_focus() {
            card = cardComponent.createObject(root, {extras: extras});
            verify(card !== null);
            const watcher = process("clipboardWatcher");
            extras.setRecording(true);
            send(watcher, {ready: true});
            send(watcher, {text: "second"});
            send(watcher, {text: "first"});
            let del = findChild(card, "clipboardDeleteEntry");
            verify(del !== null);
            del.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(extras.history.length, 1);
            tryVerify(() => findChild(card, "clipboardCopyEntry").activeFocus);
            del = findChild(card, "clipboardDeleteEntry");
            del.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(extras.history.length, 0);
            tryVerify(() => findChild(card, "clipboardHistorySearch").activeFocus);
            extras.setRecording(false);
            stop(watcher);
        }
        // Power mode and "화면 켜 두기" live once, in the control center.
        function test_card_keeps_clipboard_and_input_without_power_duplicates() {
            card = cardComponent.createObject(root, {extras: extras});
            verify(card !== null);
            compare(extras.powerViewers.length, 0, "the card no longer polls power profiles");
            verify(findChild(card, "keepAwakeToggle") === null);
            for (const name of ["clipboardRecordingToggle", "imeCandidateToggle", "liveThumbnailsToggle"]) {
                const control = findChild(card, name);
                verify(control !== null && control.visible, name);
                verify(control.height >= 48, name + " touch target");
            }
            const texts = [];
            const walk = item => {
                if (typeof item.text === "string") texts.push(item.text);
                for (const child of item.children) walk(child);
            };
            walk(card);
            for (const text of texts)
                for (const duplicate of ["절전", "균형", "성능", "화면 꺼짐 방지"])
                    verify(text.trim() !== duplicate, "no power or keep-awake control: " + text);
        }
        function test_awake_stops_and_ignores_late_ready() {
            const lease = process("awakeLease");
            extras.awakeMinutes = 15;
            extras.setAwake(true);
            compare(lease.command[lease.command.length - 1], "15");
            verify(extras.awakeDeadline > Date.now());
            send(lease, {ready: true});
            verify(extras.awake);
            extras.setAwake(false);
            send(lease, {ready: true});
            verify(!extras.awake);
            compare(extras.awakeDeadline, 0);
            compare(lease.sentSignals[0], 15);
            stop(lease);
        }
        function test_helper_awake_expiry_is_not_reported_as_failure() {
            const lease = process("awakeLease");
            extras.awakeMinutes = 15;
            extras.setAwake(true);
            send(lease, {ready: true});
            verify(extras.awake);
            send(lease, {expired: true});
            verify(!extras.awakeRequested);
            verify(!extras.awake);
            compare(extras.awakeDeadline, 0);
            const message = extras.awakeMessage;
            verify(message.includes("시간이 지나"));
            send(lease, {ready: true});
            stop(lease);
            compare(extras.awakeMessage, message);
            verify(!extras.awake);
        }
        function test_ime_opt_in_selection_and_stale_reply() {
            const ime = extras.ime;
            const worker = process("imeWorker");
            verify(!ime.ready);
            ime.setEnabled(true);
            send(worker, {ready: true});
            verify(ime.ready);
            const data = {revision: 2, rows: [{index: 0, label: "1", text: "한글"}],
                          cursor: 0, lookup: true, previous: false, following: true,
                          aux: "", preedit: "", auxVisible: false, preeditVisible: false,
                          rect: [20, 30, 1, 20], label: "한", labelRevision: 1};
            send(worker, {state: data});
            verify(ime.hasLookup);
            ime.send("select", 2, 2, ime.lookupSession);
            compare(worker.writes.length, 0);
            // A press recorded against an older candidate list is dropped.
            ime.send("select", 0, 1, ime.lookupSession);
            compare(worker.writes.length, 0);
            ime.send("select", 0, 2, ime.lookupSession);
            compare(JSON.parse(worker.writes[0]).revision, 2);
            send(worker, {state: Object.assign({}, data, {revision: 1, rows: []})});
            verify(ime.hasLookup);
            ime.setEnabled(false);
            send(worker, {ready: true});
            verify(!ime.ready);
            compare(worker.sentSignals[0], 15);
            stop(worker);
        }
        function test_power_provider_reopening_drops_old_reply_and_checks_requested_value() {
            const request = process("powerRequest");
            const worker = findChild(request,"bridgeWorker");
            function finish(value) {
                verify(worker.running);
                worker.stdout.text = JSON.stringify({ok:true,value:value});
                worker.stdout.streamFinished();
                worker.running = false;
                worker.exited(0,0);
                tryVerify(() => !request.running || request.epoch === extras.powerEpoch);
            }
            extras.watchPower(first,true);
            verify(request.running);
            const previous = request.epoch;
            extras.watchPower(first,false);
            compare(extras.power,null);
            extras.watchPower(second,true);
            verify(extras.powerEpoch !== previous);
            verify(!extras.choosePower("power-saver"));
            finish({profiles:["balanced","power-saver"],active:"balanced"});
            tryVerify(() => request.running && request.epoch === extras.powerEpoch);
            compare(extras.power,null);
            finish({profiles:["balanced","power-saver"],active:"balanced"});
            tryVerify(() => !request.running);
            compare(extras.power.active,"balanced");
            verify(extras.choosePower("power-saver"));
            verify(!extras.choosePower("power-saver"));
            finish({profiles:["balanced","power-saver"],active:"balanced"});
            tryVerify(() => !request.running);
            compare(extras.power.active,"balanced");
            verify(extras.powerMessage.includes("확인하지 못했습니다"));
            verify(extras.choosePower("power-saver"));
            finish({profiles:["balanced","power-saver"],active:"power-saver"});
            tryVerify(() => !request.running);
            compare(extras.power.active,"power-saver");
            verify(extras.powerMessage.includes("변경했습니다"));
            extras.watchPower(second,false);
            compare(extras.power,null);
            verify(!extras.choosePower("balanced"));
        }
        function test_shared_power_watch_and_reopen_during_stop() {
            const watcher = process("powerWatcher");
            extras.watchPower(first, true);
            extras.watchPower(second, true);
            verify(watcher.running);
            compare(extras.powerViewers.length, 2);
            send(watcher, {ready: true});
            verify(extras.powerWatchReady);
            extras.watchPower(first, false);
            compare(watcher.sentSignals.length, 0);
            extras.watchPower(second, false);
            compare(watcher.sentSignals[0], 15);
            extras.watchPower(first, true);
            verify(extras.powerWatchStopping);
            stop(watcher);
            tryCompare(watcher, "running", true);
            send(watcher, {ready: true});
            verify(extras.powerWatchReady);
            extras.watchPower(first, false);
            stop(watcher);
        }
    }
}
