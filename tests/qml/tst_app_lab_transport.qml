// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    Shell.Config { id: config }
    Component { id: nativeState; Shell.AppLabState { theme: config } }
    Shell.AppLabTransport { id: transport }
    SignalSpy { id: completed; target: transport; signalName: "completed" }
    TestCase {
        name: "AppLabTransport"
        when: windowShown
        readonly property var process: transport.process
        function init() {
            failOnWarning(/.*/);
            transport.token = -1;
            transport.draining = false;
            transport.timingOut = false;
            process.running = false;
            process.sentSignals = [];
            findChild(transport, "appLabLaunchCheck").stop();
            findChild(transport, "appLabDeadline").stop();
            findChild(transport, "appLabKillDeadline").stop();
            findChild(transport, "appLabDrainDeadline").stop();
            completed.clear();
        }
        function test_requests_are_an_argument_array_not_a_shell_command() {
            const request = {op: "detail", appId: "org.example.Paint", note: "A ' quoted $value; $(text)"};
            verify(transport.run(7, request));
            compare(process.command.length, 4);
            compare(process.command[0], "python3");
            verify(process.command[1].endsWith("/apps/lab/cli.py"));
            compare(process.command[2], "--request");
            compare(JSON.parse(process.command[3]).note, request.note);
            verify(!transport.run(8, request));
        }
        function test_invalid_request_never_claims_the_transport() {
            const cycle = {op: "list"};
            cycle.self = cycle;
            for (const request of [null, [], "list", cycle, {toJSON: () => null}]) {
                verify(!transport.run(7, request));
                verify(transport.available);
                compare(completed.count, 0);
            }
            for (const token of [-1, 0.5, 2147483648, NaN]) {
                verify(!transport.run(token, {op: "list"}));
                verify(transport.available);
            }
            verify(transport.run(7, {op: "list"}));
        }
        function test_failed_start_reports_an_error_and_allows_retry() {
            verify(transport.run(9, {op: "list"}));
            // Quickshell FailedToStart resets running without emitting either
            // exited or streamFinished; there is no process left to drain.
            process.running = false;
            tryVerify(() => transport.available, 2000);
            compare(completed.count, 1);
            compare(completed.signalArguments[0][0], 9);
            verify(!completed.signalArguments[0][1].ok);
            verify(completed.signalArguments[0][1].outcomeUnknown !== true);
            verify(!findChild(transport, "appLabDeadline").running);
            verify(!findChild(transport, "appLabKillDeadline").running);
            verify(transport.run(19, {op: "list"}), "a failed executable launch must not poison later requests");
            process.stdout.text = '{"ok":true,"apps":[]}';
            process.stdout.streamFinished();
            process.running = false;
            process.exited(0, 0);
            compare(completed.count, 2);
            verify(completed.signalArguments[1][1].ok);
        }
        function test_failed_start_after_initial_probe_still_allows_retry() {
            verify(transport.run(29, {op: "list"}));
            const launch = findChild(transport, "appLabLaunchCheck");
            launch.stop();
            launch.triggered();
            verify(!transport.available, "the initial probe must not interrupt an existing process");
            compare(completed.count, 0);
            // A slow executable lookup can fail after that first probe.
            process.running = false;
            tryVerify(() => transport.available, 2000);
            compare(completed.count, 1);
            compare(completed.signalArguments[0][0], 29);
            verify(!completed.signalArguments[0][1].ok);
            verify(!launch.running);
        }
        function test_failed_start_just_before_timeout_releases_the_process() {
            verify(transport.run(49, {op: "list"}));
            process.running = false;
            // Failure rearms the launch check, but the existing deadline may
            // fire first. It must not wait for events no child can produce.
            findChild(transport, "appLabDeadline").triggered();
            verify(transport.available);
            compare(completed.count, 1);
            compare(completed.signalArguments[0][0], 49);
            verify(!completed.signalArguments[0][1].ok);
            findChild(transport, "appLabLaunchCheck").triggered();
            compare(completed.count, 1);
        }
        function test_failed_start_after_timeout_only_releases_the_old_request() {
            verify(transport.run(59, {op: "list"}));
            findChild(transport, "appLabDeadline").triggered();
            compare(completed.count, 1);
            verify(!transport.available);
            // The stand-in's writable bool differs from native Process:
            // SIGTERM leaves native running=true until the child really ends.
            process.running = true;
            process.running = false;
            tryVerify(() => transport.available, 2000);
            compare(completed.count, 1, "a late launch failure cannot finish the timed-out request twice");
            verify(!findChild(transport, "appLabKillDeadline").running);
            verify(transport.run(69, {op: "list"}));
        }
        function test_failed_start_probe_never_releases_a_live_timed_out_child() {
            verify(transport.run(79, {op: "list"}));
            findChild(transport, "appLabDeadline").triggered();
            // Model native running remaining true after SIGTERM, even while
            // a delayed launch-check callback is still queued.
            process.running = true;
            findChild(transport, "appLabLaunchCheck").triggered();
            verify(!transport.available);
            verify(!transport.run(80, {op: "list"}));
            findChild(transport, "appLabKillDeadline").triggered();
            compare(process.sentSignals.join(","), "9");
            process.stdout.text = "";
            process.stdout.streamFinished();
            process.running = false;
            process.exited(9, 1);
            verify(transport.available);
            compare(completed.count, 1);
        }
        function test_started_child_is_not_reclassified_as_failed_to_start() {
            verify(transport.run(90, {op: "launch"}));
            process.started();
            process.running = false;
            const probe = findChild(transport, "appLabLaunchCheck");
            verify(!probe.running);
            probe.triggered();
            verify(!transport.available);
            compare(completed.count, 0);
            process.stdout.text = '{"ok":true}';
            process.stdout.streamFinished();
            process.exited(0, 0);
            compare(completed.count, 1);
            verify(completed.signalArguments[0][1].ok);
            verify(transport.available);
            // Starting evidence must be scoped to the request.
            verify(transport.run(91, {op: "launch"}));
            process.running = false;
            probe.triggered();
            compare(completed.count, 2);
            verify(!completed.signalArguments[1][1].ok);
            verify(completed.signalArguments[1][1].outcomeUnknown !== true);
        }
        function test_output_evidence_prevents_false_start_failure_at_deadline() {
            verify(transport.run(92, {op: "launch"}));
            process.stdout.text = '{"ok":true}';
            process.stdout.streamFinished();
            process.running = false;
            findChild(transport, "appLabLaunchCheck").triggered();
            compare(completed.count, 0);
            findChild(transport, "appLabDeadline").triggered();
            compare(completed.count, 1);
            verify(completed.signalArguments[0][1].outcomeUnknown);
            verify(!transport.available);
            process.exited(0, 0);
            verify(transport.available);
            compare(completed.count, 1);
        }
        function test_stream_then_exit_delivers_one_result() {
            transport.run(10, {op: "list"});
            process.stdout.text = JSON.stringify({ok: true, apps: []});
            process.stdout.streamFinished();
            compare(completed.count, 0);
            process.running = false;
            process.exited(0, 0);
            compare(completed.count, 1);
            compare(completed.signalArguments[0][0], 10);
            verify(completed.signalArguments[0][1].ok);
            process.stdout.streamFinished();
            compare(completed.count, 1);
        }
        function test_exit_then_stream_retains_backend_error() {
            transport.run(11, {op: "save-profile"});
            process.running = false;
            process.exited(1, 0);
            compare(completed.count, 0);
            process.stdout.text = JSON.stringify({ok: false, code: "write-error", message: "앱 설정을 저장하지 못했습니다."});
            process.stdout.streamFinished();
            compare(completed.count, 1);
            compare(completed.signalArguments[0][1].code, "write-error");
            verify(completed.signalArguments[0][1].outcomeUnknown !== true);
            compare(completed.signalArguments[0][1].message, "앱 설정을 저장하지 못했습니다.");
        }
        function test_invalid_output_and_unsuccessful_exit_cannot_report_success() {
            const cases = [{text: "Traceback /private/file", code: 1}, {text: "null", code: 0},
                {text: "[]", code: 0}, {text: '{"ok":true}', code: 1}];
            for (let index = 0; index < cases.length; index++) {
                verify(transport.run(index + 30, {op: "list"}));
                process.stdout.text = cases[index].text;
                process.stdout.streamFinished();
                process.running = false;
                process.exited(cases[index].code, 0);
                compare(completed.count, index + 1);
                verify(!completed.signalArguments[index][1].ok);
                verify(!completed.signalArguments[index][1].message.includes("/private"));
            }
        }
        function test_crash_status_cannot_report_a_successful_result() {
            verify(transport.run(39, {op: "list"}));
            process.stdout.text = '{"ok":true,"apps":[]}';
            process.stdout.streamFinished();
            process.running = false;
            process.exited(0, 1);
            compare(completed.count, 1);
            verify(!completed.signalArguments[0][1].ok, "a crash is a failure even with exit code zero");
            verify(completed.signalArguments[0][1].outcomeUnknown);
        }
        function test_crash_with_error_payload_is_still_an_unknown_outcome() {
            verify(transport.run(139, {op: "launch"}));
            process.stdout.text = '{"ok":false,"message":"partial"}';
            process.stdout.streamFinished();
            process.running = false;
            process.exited(0, 1);
            compare(completed.count, 1);
            verify(!completed.signalArguments[0][1].ok);
            verify(completed.signalArguments[0][1].outcomeUnknown);
        }
        function test_deferred_native_catalog_requests_once_even_when_empty() {
            const state = createTemporaryObject(nativeState, root, {preloadApps: false});
            verify(state !== null);
            tryVerify(() => state.transport !== null);
            const child = findChild(state.transport, "appLabProcess");
            verify(child !== null);
            wait(20);
            verify(!state.busy && !child.running && !state.listRequested);
            verify(state.ensureInitialList());
            verify(state.listRequested && state.busy && child.running);
            verify(!state.ensureInitialList());
            child.stdout.text = '{"ok":true,"apps":[]}';
            child.stdout.streamFinished();
            child.running = false;
            child.exited(0, 0);
            verify(!state.busy);
            compare(state.apps.length, 0);
            verify(!state.ensureInitialList());
            verify(state.refresh(), "manual refresh must not be blocked by the initial latch");
            child.stdout.text = '{"ok":true,"apps":[]}';
            child.stdout.streamFinished();
            child.running = false;
            child.exited(0, 0);
            verify(!state.busy);
        }

        function test_native_state_loads_its_transport_and_requests_the_catalog() {
            const state = nativeState.createObject(root);
            verify(state !== null);
            tryVerify(() => state.transport !== null && state.busy);
            const child = findChild(state.transport, "appLabProcess");
            compare(JSON.parse(child.command[3]).op, "list");
            child.stdout.text = '{"ok":true,"apps":[]}';
            child.stdout.streamFinished();
            child.running = false;
            child.exited(0, 0);
            verify(!state.busy);
            compare(state.apps.length, 0);
            state.destroy();
        }
        function test_timeout_cannot_reuse_the_process_until_old_stream_and_exit_drain() {
            verify(transport.available);
            verify(transport.run(40, {op: "list"}));
            const deadline = findChild(transport, "appLabDeadline");
            deadline.triggered();
            compare(completed.count, 1);
            compare(completed.signalArguments[0][0], 40);
            verify(!completed.signalArguments[0][1].ok);
            verify(completed.signalArguments[0][1].outcomeUnknown);
            verify(!transport.available);
            verify(!transport.run(41, {op: "detail", appId: "example.new"}));
            process.stdout.text = '{"ok":true,"apps":[{"id":"old"}]}';
            process.stdout.streamFinished();
            verify(!transport.available, "stdout alone is not enough to reuse the process");
            verify(!transport.run(41, {op: "detail", appId: "example.new"}));
            process.exited(0, 0);
            verify(transport.available);
            compare(completed.count, 1, "late success does not complete the timed-out request twice");
            verify(transport.run(41, {op: "detail", appId: "example.new"}));
            process.running = false;
            process.exited(0, 0);
            compare(completed.count, 1);
            process.stdout.text = '{"ok":true,"app":{"id":"example.new"}}';
            process.stdout.streamFinished();
            compare(completed.count, 2);
            compare(completed.signalArguments[1][0], 41);
            compare(completed.signalArguments[1][1].app.id, "example.new");
        }
        function test_timeout_forces_a_stuck_helper_to_exit_before_retry() {
            verify(transport.run(60, {op: "list"}));
            findChild(transport, "appLabDeadline").triggered();
            compare(completed.count, 1);
            const grace = findChild(transport, "appLabKillDeadline");
            verify(grace.running);
            grace.triggered();
            compare(process.sentSignals.join(","), "9");
            verify(!transport.available);
            verify(!transport.run(61, {op: "list"}));
            process.exited(9, 1);
            verify(!transport.available, "exit still waits for the buffered output to close");
            process.stdout.text = "";
            process.stdout.streamFinished();
            verify(transport.available);
            compare(completed.count, 1, "the forced exit does not report completion twice");
            verify(!grace.running);
            verify(transport.run(61, {op: "list"}));
            grace.triggered();
            compare(process.sentSignals.length, 1, "a stale grace event cannot kill a new request");
            process.stdout.text = '{"ok":true,"apps":[]}';
            process.stdout.streamFinished();
            process.running = false;
            process.exited(0, 0);
            compare(completed.count, 2);
            verify(completed.signalArguments[1][1].ok);
        }
        function test_failed_start_reports_an_error_and_frees_the_transport() {
            const check = findChild(transport, "appLabLaunchCheck");
            verify(transport.run(80, {op: "list"}));
            verify(check.running);
            check.triggered();
            compare(completed.count, 0, "a helper that is still running is left alone");
            process.running = false;  // The executable never started: no exited, no stream.
            check.triggered();
            compare(completed.count, 1);
            compare(completed.signalArguments[0][0], 80);
            verify(!completed.signalArguments[0][1].ok);
            verify(completed.signalArguments[0][1].message.length > 0);
            verify(transport.available);
            verify(transport.run(81, {op: "list"}));
            process.stdout.text = '{"ok":true,"apps":[]}';
            process.stdout.streamFinished();
            process.running = false;
            process.exited(0, 0);
            compare(completed.count, 2);
            verify(completed.signalArguments[1][1].ok);
            verify(!check.running);
        }
        function test_exited_without_eof_replaces_only_the_dead_worker() {
            verify(transport.run(150, {op: "launch"}));
            const retired = process;
            const drain = findChild(transport, "appLabDrainDeadline");
            const limit = findChild(transport, "appLabDeadline");
            retired.running = false;
            retired.exited(0, 0);
            compare(completed.count, 0);
            verify(drain.running);
            verify(!transport.available);
            verify(!transport.run(151, {op: "list"}));
            drain.stop();
            drain.triggered();
            tryVerify(() => transport.available);
            compare(completed.count, 1);
            compare(completed.signalArguments[0][0], 150);
            verify(completed.signalArguments[0][1].outcomeUnknown);
            verify(process !== retired);
            verify(!limit.running);
            compare(process.command.length, 0, "the lost launch must never be replayed");
            verify(transport.run(151, {op: "list"}));
            // A retired object's callbacks (or a null reference after deletion)
            // cannot contribute output or an exit to this new request.
            transport.acceptOutput(retired, '{"ok":true,"apps":[{"id":"old"}]}');
            transport.acceptExit(retired, 0, 0);
            drain.triggered();
            compare(completed.count, 1);
            verify(!transport.available);
            process.stdout.text = '{"ok":true,"apps":[{"id":"new"}]}';
            process.stdout.streamFinished();
            process.running = false;
            process.exited(0, 0);
            compare(completed.count, 2);
            compare(completed.signalArguments[1][0], 151);
            compare(completed.signalArguments[1][1].apps[0].id, "new");
        }
        function test_timeout_then_exit_without_eof_recovers_without_second_completion() {
            verify(transport.run(160, {op: "launch"}));
            const retired = process;
            const drain = findChild(transport, "appLabDrainDeadline");
            findChild(transport, "appLabDeadline").triggered();
            compare(completed.count, 1);
            verify(completed.signalArguments[0][1].outcomeUnknown);
            // No exit yet: even a stale recovery event cannot replace a live helper.
            retired.running = true;
            drain.triggered();
            compare(process, retired);
            verify(!transport.available);
            retired.exited(9, 1);
            verify(drain.running);
            drain.stop();
            drain.triggered();
            compare(process, retired, "running must be false as well as exit observed");
            verify(!transport.available);
            retired.running = false;
            verify(drain.running);
            drain.stop();
            drain.triggered();
            tryVerify(() => transport.available);
            verify(process !== retired);
            compare(completed.count, 1);
            verify(!findChild(transport, "appLabKillDeadline").running);
            verify(transport.run(161, {op: "list"}));
            process.stdout.text = '{"ok":true,"apps":[]}';
            process.stdout.streamFinished();
            process.running = false;
            process.exited(0, 0);
            compare(completed.count, 2);
            compare(completed.signalArguments[1][0], 161);
        }
        function test_eof_during_grace_preserves_real_response_and_worker() {
            verify(transport.run(170, {op: "list"}));
            const same = process;
            const drain = findChild(transport, "appLabDrainDeadline");
            process.running = false;
            process.exited(0, 0);
            verify(drain.running);
            process.stdout.text = '{"ok":true,"apps":[]}';
            process.stdout.streamFinished();
            compare(completed.count, 1);
            verify(completed.signalArguments[0][1].ok);
            verify(!drain.running);
            drain.triggered();
            verify(transport.available);
            compare(process, same);
            verify(transport.run(171, {op: "list"}));
            drain.triggered();
            compare(process, same);
            verify(!transport.available);
            compare(completed.count, 1);
        }
        function test_normal_timeout_drain_cancels_the_force_kill() {
            verify(transport.run(70, {op: "list"}));
            findChild(transport, "appLabDeadline").triggered();
            const grace = findChild(transport, "appLabKillDeadline");
            verify(grace.running);
            process.stdout.text = "";
            process.stdout.streamFinished();
            process.exited(15, 1);
            verify(!grace.running);
            compare(process.sentSignals.length, 0);
            verify(transport.available);
            compare(completed.count, 1);
        }
    }
}
