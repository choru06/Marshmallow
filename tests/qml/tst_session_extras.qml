// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell

Item {
    id: root
    width: 600
    height: 400
    Component { id: extrasComponent; Shell.SessionExtras {} }
    QtObject { id: first }
    QtObject { id: second }
    TestCase {
        name: "SessionExtras"
        when: windowShown
        property var extras
        function init() {
            failOnWarning(/.*/);
            extras = createTemporaryObject(extrasComponent, root);
            verify(extras !== null);
            Quickshell.clipboardText = "";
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
        function test_clipboard_opt_in_delete_and_ignore_late_data() {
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
            extras.setRecording(false);
            send(watcher, {text: "late"});
            compare(extras.history.length, 0);
            compare(watcher.sentSignals[0], 15);
            stop(watcher);
            compare(extras.recordingReady, false);
        }
        function test_clipboard_expiry_clears_history_and_blocks_late_data() {
            const watcher = process("clipboardWatcher");
            extras.recordingMinutes = 15;
            extras.setRecording(true);
            compare(watcher.command[watcher.command.length - 1], "15");
            verify(extras.recordingDeadline > Date.now());
            send(watcher, {text: "before ready"});
            compare(extras.history.length, 0);
            send(watcher, {ready: true});
            send(watcher, {text: "record"});
            compare(extras.history.length, 1);
            send(watcher, {expired: true});
            compare(extras.recording, false);
            compare(extras.recordingDeadline, 0);
            compare(extras.history.length, 0);
            send(watcher, {text: "late"});
            compare(extras.history.length, 0);
            stop(watcher);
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
            ime.send("select", 2);
            compare(worker.writes.length, 0);
            ime.send("select", 0);
            compare(JSON.parse(worker.writes[0]).revision, 2);
            send(worker, {state: Object.assign({}, data, {revision: 1, rows: []})});
            verify(ime.hasLookup);
            ime.setEnabled(false);
            send(worker, {ready: true});
            verify(!ime.ready);
            compare(worker.sentSignals[0], 15);
            stop(worker);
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
