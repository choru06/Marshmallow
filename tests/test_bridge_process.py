#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the production JSON request state machine with Qt signals and timers.

Only the external Quickshell Process is replaced. EOF, exit, failed startup and
kill acknowledgement are delivered separately to reproduce transport races.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

try:
    from PySide6.QtCore import QObject, QCoreApplication, QEvent, QUrl, qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QJSValue, QQmlComponent, QQmlEngine
    from PySide6.QtTest import QTest
except ImportError:
    if "--require-runtime" in sys.argv:
        raise SystemExit("PySide6 is required for bridge-process tests")
    print("SKIP: PySide6 is unavailable; use --require-runtime in CI")
    raise SystemExit(0)

ROOT = Path(__file__).resolve().parents[1]
APP = QGuiApplication.instance() or QGuiApplication([])


def variant(value):
    return value.toVariant() if hasattr(value, "toVariant") else value


def call(obj, method, *args):
    # Invoke from JavaScript like production QML. Crossing through QVariant
    # can turn an actual JavaScript array back into a Qt sequence wrapper.
    engine = QQmlEngine.contextForObject(obj).engine()
    invoke = engine.evaluate("(target, name, args) => target[name](...JSON.parse(args))")
    result = invoke.call([engine.newQObject(obj), QJSValue(method), QJSValue(json.dumps(args))])
    if result.isError():
        raise AssertionError(result.toString())
    return result.toVariant()


class BridgeProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mm-bridge-process-")
        self.addCleanup(self.temp.cleanup)
        imports = Path(self.temp.name)
        quickshell = imports / "Quickshell"
        io = quickshell / "Io"
        io.mkdir(parents=True)
        (quickshell / "qmldir").write_text("module Quickshell\nsingleton Quickshell 1.0 Quickshell.qml\nScope 1.0 Scope.qml\n")
        (quickshell / "Quickshell.qml").write_text(
            "pragma Singleton\nimport QtQml\nQtObject { function env(name) { return null; } }\n")
        (quickshell / "Scope.qml").write_text("import QtQml\nQtObject { default property list<QtObject> data }\n")
        (io / "qmldir").write_text("module Quickshell.Io\nProcess 1.0 Process.qml\nStdioCollector 1.0 StdioCollector.qml\n")
        (io / "StdioCollector.qml").write_text(
            'import QtQml\nQtObject { property string text: ""; signal streamFinished() }\n')
        (io / "Process.qml").write_text('''import QtQml
QtObject {
    property var command: []
    property var environment: ({})
    property bool running: false
    // Drive the PID from explicit fixture state, not a Python setProperty
    // override of a live QML binding (which can reevaluate on runningChanged).
    property var pendingPid: 0
    property var processId: running ? (deferStart ? pendingPid : 1234) : null
    property bool failStart: false
    property bool deferStart: false
    property bool exitOnStart: false
    property QtObject stdout
    property int starts: 0
    property var kills: []
    signal started()
    signal exited(int code, int status)
    onRunningChanged: if (running) {
        starts++;
        if (failStart) running = false;
        else if (!deferStart) {
            started();
            if (exitOnStart) finish(0,0);
        }
    }
    function output(payload) {
        stdout.text = payload;
        stdout.streamFinished();
    }
    function finish(code, status) {
        running = false;
        exited(code, status);
    }
    function complete(payload, code, status) {
        output(payload);
        finish(code, status);
    }
    function exitBeforeOutput(payload, code, status) {
        finish(code, status);
        output(payload);
    }
    function signal(number) { kills = kills.concat([number]); }
}
''')
        self.warnings = []
        previous = qInstallMessageHandler(lambda kind, context, text: self.warnings.append(text))
        self.addCleanup(lambda: qInstallMessageHandler(previous))
        self.engine = QQmlEngine()
        self.engine.addImportPath(str(imports))
        self.component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(ROOT / "companion-shell/BridgeProcess.qml")))
        self.assertEqual(self.component.status(), QQmlComponent.Ready,
                         "\n".join(error.toString() for error in self.component.errors()))
        self.request = self.component.create()
        self.assertIsNotNone(self.request)
        self.worker = self.request.findChild(QObject, "bridgeWorker")
        self.assertIsNotNone(self.worker)
        self.results = []
        self.running_at_finish = []
        self.request.finished.connect(self.record)

    def tearDown(self):
        self.request.deleteLater()
        self.component.deleteLater()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.warnings, [])

    def record(self, result):
        self.results.append(variant(result))
        self.running_at_finish.append(self.request.property("running"))

    def start(self, command=None):
        command = ["bridge-fixture", "status"] if command is None else command
        self.assertTrue(call(self.request, "start", command))
        self.assertTrue(self.request.property("running"))

    def finish(self, payload, code=0, status=0):
        call(self.worker, "complete", payload, code, status)
        QTest.qWait(10)

    def test_valid_reply_finishes_after_releasing_busy_state(self):
        self.start()
        expected = {"ok": True, "value": {"wifi": None}}
        self.finish(json.dumps(expected))
        self.assertEqual(self.results, [expected])
        self.assertEqual(self.running_at_finish, [False])
        self.assertFalse(self.request.property("running"))

    def test_stdout_eof_does_not_finish_a_running_process(self):
        self.start()
        call(self.worker, "output", '{"ok":true,"value":1}')
        QTest.qWait(30)
        self.assertEqual(self.results, [])
        self.assertTrue(self.request.property("running"))
        self.assertFalse(call(self.request, "start", ["another-request"]))
        call(self.worker, "finish", 0, 0)
        QTest.qWait(10)
        self.assertEqual(self.results, [{"ok": True, "value": 1}])

    def test_exit_signal_before_stream_callback_keeps_reply(self):
        self.start()
        call(self.worker, "exitBeforeOutput", '{"ok":true,"value":2}', 0, 0)
        QTest.qWait(10)
        self.assertEqual(self.results, [{"ok": True, "value": 2}])

    def test_exit_can_precede_stdout_by_more_than_one_event_turn(self):
        self.start()
        call(self.worker, "finish", 0, 0)
        QTest.qWait(50)
        self.assertTrue(self.request.property("running"))
        self.assertEqual(self.results, [])
        call(self.worker, "output", '{"ok":true,"value":3}')
        QTest.qWait(10)
        self.assertEqual(self.results, [{"ok": True, "value": 3}])

    def test_fast_exit_and_queued_startup_check_preserve_drain(self):
        self.worker.setProperty("exitOnStart", True)
        self.start()
        self.assertTrue(self.worker.property("exitDone"))
        call(self.request, "checkLaunch")
        self.assertEqual(self.results, [])
        self.assertTrue(self.request.property("running"))
        call(self.worker, "output", '{"ok":true,"value":"fast"}')
        QTest.qWait(10)
        self.assertEqual(self.results, [{"ok": True, "value": "fast"}])

    def test_busy_release_cannot_start_next_request_before_result_delivery(self):
        self.start()
        premature = []
        accepted = []

        def on_active():
            if not self.request.property("active"):
                premature.append(call(self.request, "start", ["premature"]))

        def on_finished(_result):
            accepted.append(call(self.request, "start", ["next"]))

        self.request.activeChanged.connect(on_active)
        self.request.finished.connect(on_finished)
        try:
            self.finish('{"ok":true,"value":"old"}')
            self.assertEqual(premature, [False])
            self.assertEqual(accepted, [True])
            self.assertEqual(self.results, [{"ok": True, "value": "old"}])
            self.assertEqual(variant(self.worker.property("command")), ["next"])
        finally:
            self.request.activeChanged.disconnect(on_active)
            self.request.finished.disconnect(on_finished)
        self.finish('{"ok":true,"value":"new"}')
        self.assertEqual(self.results[-1], {"ok": True, "value": "new"})

    def test_malformed_scalar_array_and_missing_ok_are_rejected(self):
        for payload in ("", "{", "null", "true", "42", '"ok"', "[]", "{}", '{"ok":1}', '{"ok":"true"}'):
            with self.subTest(payload=payload):
                self.start()
                self.finish(payload)
                self.assertEqual(self.results[-1], {"ok": False, "error": "invalid-response"})

    def test_ok_reply_cannot_hide_nonzero_exit_or_crash(self):
        for code, status in ((1, 0), (0, 1), (9, 1)):
            with self.subTest(code=code, status=status):
                self.start()
                self.finish('{"ok":true,"value":1}', code, status)
                self.assertEqual(self.results[-1], {"ok": False, "error": "process-exit"})

    def test_normal_bridge_error_preserves_specific_message(self):
        expected = {"ok": False, "error": "window-closed", "message": "창이 닫혔습니다."}
        for code in (0, 1):
            with self.subTest(code=code):
                self.start()
                self.finish(json.dumps(expected), code, 0)
                self.assertEqual(self.results[-1], expected)

    def test_failed_start_releases_request_without_exit_signal(self):
        self.worker.setProperty("failStart", True)
        self.start()
        self.assertFalse(self.worker.property("running"))
        self.assertFalse(call(self.request, "start", ["while-starting"]))
        QTest.qWait(1150)
        self.assertEqual(self.results, [{"ok": False, "error": "process-exit"}])
        self.assertFalse(self.request.property("running"))
        self.worker.setProperty("failStart", False)
        self.start()
        self.finish('{"ok":true}')
        self.assertTrue(self.results[-1]["ok"])

    def test_deadline_waits_for_killed_process_exit_and_reports_timeout(self):
        self.request.setProperty("timeoutMs", 30)
        self.start()
        call(self.worker, "output", '{"ok":true}')
        QTest.qWait(80)
        self.assertEqual(variant(self.worker.property("kills")), [9])
        self.assertEqual(self.results, [])
        self.assertTrue(self.request.property("running"))
        call(self.worker, "finish", 9, 1)
        QTest.qWait(10)
        self.assertEqual(self.results, [{"ok": False, "error": "timeout"}])
        self.assertFalse(self.request.property("running"))
        self.request.setProperty("timeoutMs", 45000)
        self.start()
        self.finish('{"ok":true}')
        self.assertTrue(self.results[-1]["ok"])

    def test_pre_pid_timeout_never_signals_the_process_group(self):
        for pid in (0, None):
            with self.subTest(pid=pid):
                self.worker.setProperty("deferStart", True)
                self.worker.setProperty("pendingPid", pid)
                self.request.setProperty("timeoutMs", 30)
                self.start()
                # Assert the fixture actually represents the pre-PID state.
                self.assertEqual(variant(self.worker.property("processId")), pid)
                before = len(self.results)
                QTest.qWait(80)
                self.assertEqual(variant(self.worker.property("kills")), [])
                self.assertEqual(self.results[before:], [{"ok": False, "error": "timeout"}])
                self.assertFalse(self.request.property("running"))
        self.worker.setProperty("deferStart", False)
        self.request.setProperty("timeoutMs", 45000)
        self.start()
        self.assertEqual(variant(self.worker.property("processId")), 1234)
        self.finish('{"ok":true}')
        self.assertTrue(self.results[-1]["ok"])

    def test_late_pid_notification_terminates_only_once(self):
        self.worker.setProperty("deferStart", True)
        self.assertTrue(self.worker.setProperty("pendingPid", 0))
        self.start()
        self.assertEqual(variant(self.worker.property("processId")), 0)
        # Cancellation may already be in flight while the provider still
        # reports running. Simulate that observation without changing running.
        self.request.setProperty("timedOut", True)
        self.assertTrue(self.worker.setProperty("pendingPid", 1234))
        self.assertEqual(variant(self.worker.property("kills")), [9])
        call(self.request, "workerStateChanged", self.request.property("serial"))
        self.assertEqual(variant(self.worker.property("kills")), [9])
        call(self.worker, "finish", 9, 1)
        QTest.qWait(20)
        self.assertEqual(self.results, [{"ok": False, "error": "timeout"}])
        self.assertFalse(self.request.property("running"))

    def test_start_failure_after_watchdog_finishes_without_exit(self):
        self.worker.setProperty("deferStart", True)
        self.start()
        call(self.request, "checkLaunch")
        self.assertEqual(self.results, [])
        self.worker.setProperty("running", False)
        QTest.qWait(30)
        self.assertEqual(self.results, [{"ok": False, "error": "process-exit"}])
        self.assertFalse(self.request.property("running"))
        self.worker.setProperty("deferStart", False)
        self.start()
        self.finish('{"ok":true}')
        self.assertTrue(self.results[-1]["ok"])

    def test_queued_launch_check_cannot_discard_stdout_after_exit(self):
        self.start()
        launch = self.request.findChild(QObject, "bridgeLaunchCheck")
        self.assertIsNotNone(launch)
        call(self.worker, "finish", 0, 0)
        # Simulate an already-delivered startup watchdog callback after exit.
        launch.triggered.emit()
        self.assertEqual(self.results, [])
        self.assertTrue(self.request.property("running"))
        call(self.worker, "output", '{"ok":true,"value":"committed"}')
        QTest.qWait(10)
        self.assertEqual(self.results, [{"ok": True, "value": "committed"}])

    def test_exit_before_execution_deadline_keeps_late_stdout(self):
        self.request.setProperty("timeoutMs", 40)
        self.start()
        call(self.worker, "finish", 0, 0)
        QTest.qWait(90)
        self.assertEqual(self.results, [])
        self.assertTrue(self.request.property("running"))
        self.assertFalse(self.request.property("timedOut"))
        self.assertEqual(variant(self.worker.property("kills")), [])
        call(self.worker, "output", '{"ok":true,"value":"committed"}')
        QTest.qWait(10)
        self.assertEqual(self.results, [{"ok": True, "value": "committed"}])

    def test_exit_before_deadline_preserves_specific_failure_and_bounded_drain(self):
        self.request.setProperty("timeoutMs", 40)
        self.start()
        call(self.worker, "finish", 1, 0)
        QTest.qWait(90)
        self.assertEqual(self.results, [])
        call(self.worker, "output", '{"ok":false,"error":"specific"}')
        QTest.qWait(10)
        self.assertEqual(self.results, [{"ok": False, "error": "specific"}])
        self.start()
        call(self.worker, "finish", 0, 0)
        QTest.qWait(650)
        self.assertEqual(self.results[-1], {"ok": False, "error": "invalid-response"})
        self.assertFalse(self.request.property("running"))

    def test_next_request_never_reuses_previous_stdout(self):
        self.start()
        self.finish('{"ok":true,"value":"old"}')
        self.start()
        call(self.worker, "finish", 0, 0)
        QTest.qWait(650)
        self.assertEqual(self.results, [{"ok": True, "value": "old"},
                                        {"ok": False, "error": "invalid-response"}])

    def test_duplicate_and_stale_completions_are_ignored(self):
        self.start()
        ticket = self.worker.property("ticket")
        call(self.worker, "complete", '{"ok":true,"value":1}', 0, 0)
        call(self.worker, "finish", 0, 0)
        QTest.qWait(10)
        self.assertEqual(len(self.results), 1)
        self.start()
        call(self.request, "complete", ticket, 0, 0)
        self.assertEqual(len(self.results), 1)
        self.assertTrue(self.request.property("running"))
        self.finish('{"ok":true,"value":2}')
        self.assertEqual(self.results[-1], {"ok": True, "value": 2})

    def test_busy_start_does_not_replace_command_or_add_another_process(self):
        self.start(["first", "argument"])
        self.assertFalse(call(self.request, "start", ["second"]))
        self.assertEqual(self.worker.property("starts"), 1)
        self.assertEqual(variant(self.worker.property("command")), ["first", "argument"])
        self.finish('{"ok":true}')

    def test_private_environment_is_scoped_to_one_request(self):
        payload = {"MARSHMALLOW_RDP_PAYLOAD": "fixture-only"}
        self.assertTrue(call(self.request, "startWithEnvironment", ["first"], payload))
        self.assertEqual(variant(self.worker.property("environment")), payload)
        self.assertFalse(call(self.request, "startWithEnvironment", ["second"], {"OTHER": "ignored"}))
        self.assertEqual(variant(self.worker.property("environment")), payload)
        self.finish('{"ok":true}')
        self.assertEqual(variant(self.worker.property("environment")), {})
        self.start(["second"])
        self.assertEqual(variant(self.worker.property("environment")), {})
        self.finish('{"ok":true}')

    def test_invalid_commands_do_not_acquire_busy_state(self):
        for command in ([], "echo not-an-array", {}, None, [""], [None], ["helper", 42],
                        ["helper", {}], ["helper", "bad\0arg"]):
            with self.subTest(command=command):
                self.assertFalse(call(self.request, "start", command))
                self.assertFalse(self.request.property("running"))
        self.assertEqual(self.worker.property("starts"), 0)

    def test_invalid_environment_does_not_acquire_busy_state(self):
        for environment in ({"PAYLOAD": 42}, {"PAYLOAD": {}}, {"": "x"},
                            {"BAD=KEY": "x"}, {"BAD\0KEY": "x"}, {"PAYLOAD": "x\0y"}):
            with self.subTest(environment=environment):
                self.assertFalse(call(self.request, "startWithEnvironment", ["helper"], environment))
                self.assertFalse(self.request.property("running"))
        self.assertEqual(self.worker.property("starts"), 0)
        self.assertTrue(call(self.request, "startWithEnvironment", ["helper", ""],
                             {"EMPTY": "", "REMOVE": None}))
        self.finish('{"ok":true}')

    def test_duplicate_transport_callbacks_do_not_replace_first_evidence(self):
        self.start()
        call(self.worker, "output", '{"ok":true,"value":"first"}')
        call(self.worker, "output", '{"ok":true,"value":"duplicate"}')
        call(self.worker, "finish", 0, 0)
        call(self.worker, "finish", 9, 1)
        QTest.qWait(10)
        self.assertEqual(self.results, [{"ok": True, "value": "first"}])
        self.assertFalse(self.request.property("running"))


if __name__ == "__main__":
    unittest.main(argv=[arg for arg in sys.argv if arg != "--require-runtime"])
