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
        readonly property var process: findChild(transport, "appLabProcess")
        function init() {
            transport.token = -1;
            transport.draining = false;
            transport.timingOut = false;
            process.running = false;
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
    }
}
