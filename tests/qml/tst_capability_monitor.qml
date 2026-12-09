// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    Component {
        id: monitorFactory
        Shell.CapabilityMonitor {}
    }
    TestCase {
        name: "SharedCapabilityMonitor"
        when: windowShown

        function createMonitor(standalone) {
            const monitor = createTemporaryObject(monitorFactory, root, {standaloneMode: standalone});
            verify(monitor !== null);
            verify(monitor.running);
            return monitor;
        }
        function worker(monitor) {
            return findChild(findChild(monitor, "capabilityRequest"), "bridgeWorker");
        }
        function reply(monitor, result, code, exitFirst) {
            const process = worker(monitor);
            if (exitFirst) {
                process.running = false;
                process.exited(code, 0);
            }
            process.stdout.text = JSON.stringify(result);
            process.stdout.streamFinished();
            if (!exitFirst) {
                process.running = false;
                process.exited(code, 0);
            }
            wait(0);
        }
        function test_refresh_in_bridge_retirement_gap_coalesces() {
            const monitor = createMonitor(true);
            const request = findChild(monitor, "capabilityRequest");
            let observed = 0;
            function onBridgeRunningChanged() {
                if (!request.running) {
                    observed++;
                    monitor.refresh();
                    monitor.refresh();
                }
            }
            request.runningChanged.connect(onBridgeRunningChanged);
            reply(monitor, {ok:true, value:{session:["lock"], pending:[]}}, 0, false);
            request.runningChanged.disconnect(onBridgeRunningChanged);
            compare(observed, 1);
            tryCompare(request, "serial", 2);
            verify(monitor.state.session.includes("lock"));
            verify(!monitor.refreshQueued);
            reply(monitor, {ok:true, value:{session:["logout"], pending:[]}}, 0, false);
            tryCompare(monitor, "running", false);
            compare(monitor.state.session, ["logout"]);
        }

        function test_initial_probe_shared_and_explicit_refresh_coalesced() {
            const monitor = createMonitor(false);
            const request = findChild(monitor, "capabilityRequest");
            compare(request.serial, 1);
            for (let output = 0; output < 8; ++output) verify(!monitor.probe(false));
            compare(request.serial, 1);
            monitor.refresh();
            monitor.refresh();
            verify(monitor.refreshQueued);
            reply(monitor, {ok:true, value:{shortcuts:["Overview"], capture:true, pending:[]}}, 0, false);
            tryCompare(request, "serial", 2);
            compare(monitor.state.shortcuts, ["Overview"]);
            verify(monitor.state.capture);
            verify(!monitor.refreshQueued);
            reply(monitor, {ok:true, value:{modules:["kcm_kscreen"], pending:[]}}, 0, true);
            tryCompare(monitor, "running", false);
            compare(monitor.state.modules, ["kcm_kscreen"]);
            verify(monitor.state.complete);
            for (let output = 0; output < 8; ++output) verify(!monitor.probe(false));
            compare(request.serial, 2, "new consumers do not re-probe a complete snapshot");
            verify(monitor.state.capture, "Plasma discoveries survive later partial replies");
        }
        function test_standalone_failed_exit_revokes_permissions_and_retries() {
            const monitor = createMonitor(true);
            reply(monitor, {ok:true, value:{session:["lock","logout","suspend"], nativeSuspend:true, pending:[]}}, 0, false);
            tryCompare(monitor, "running", false);
            verify(monitor.state.nativeSuspend);
            verify(monitor.state.session.includes("suspend"));
            verify(monitor.probe(true), "standalone control center refreshes a complete snapshot");
            reply(monitor, {ok:true, value:{session:["suspend"], nativeSuspend:true, pending:[]}}, 1, true);
            tryCompare(monitor, "running", false);
            compare(monitor.state.session, []);
            verify(!monitor.state.nativeSuspend);
            verify(!monitor.state.complete);
            const retry = findChild(monitor, "capabilityRetry");
            verify(retry.running);
            compare(retry.interval, 2000);
        }
    }
}
