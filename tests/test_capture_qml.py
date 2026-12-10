#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run production capture state and panel with Qt; only process I/O is stubbed."""
import base64
import json
import struct
import zlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

try:
    from PySide6.QtCore import QObject, QCoreApplication, QEvent, QMetaObject, QPointF, QUrl, Qt, Q_ARG, Q_RETURN_ARG, qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtTest import QTest
except ImportError:
    # Same policy as the repository's other PySide6 suites: CI passes
    # --require-runtime and fails; a local run without PySide6 reports SKIP.
    # The two-output capture state also runs without PySide6 in
    # tests/qml/tst_capture_outputs.qml (tests/shell_components.py).
    if "--require-runtime" in sys.argv:
        raise SystemExit("PySide6 is required: capture state/input tests must not silently skip")
    print("SKIP: PySide6 is unavailable; use --require-runtime in CI")
    raise SystemExit(0)

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "companion-shell"
APP = QGuiApplication.instance() or QGuiApplication([])
IMAGE = {"file": "marshmallow-20261202-123456-test_123.png",
         "folder": "/fixture/한글 사진/Screenshots",
         "path": "/fixture/한글 사진/Screenshots/marshmallow-20261202-123456-test_123.png",
         "url": "file:///fixture/image.png"}


def variant(value):
    return value.toVariant() if hasattr(value, "toVariant") else value


def call(obj, method, *args):
    engine = QQmlEngine.contextForObject(obj).engine()
    args = [engine.evaluate("(" + json.dumps(arg) + ")") if isinstance(arg, (list, dict)) else arg for arg in args]
    return variant(QMetaObject.invokeMethod(obj, method, Q_RETURN_ARG("QVariant"),
                   *[Q_ARG("QVariant", arg) for arg in args]))


class CaptureFixture(unittest.TestCase):
    # The standalone session exports the Rust daemon; Plasma does not.
    DAEMON = ""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mm-capture-qt-")
        self.addCleanup(self.temp.cleanup)
        imports = Path(self.temp.name)
        quickshell = imports / "Quickshell"
        io = quickshell / "Io"
        io.mkdir(parents=True)
        (quickshell / "qmldir").write_text("module Quickshell\nsingleton Quickshell 1.0 Quickshell.qml\nScope 1.0 Scope.qml\n")
        (quickshell / "Scope.qml").write_text("import QtQml\nQtObject { default property list<QtObject> data }\n")
        (quickshell / "Quickshell.qml").write_text('''pragma Singleton
import QtQml
QtObject {
    property string clipboardText: ""
    function shellPath(path) { return ROOT + "/" + path; }
    function iconPath(name, fallback) { return ""; }
    function env(name) { return name === "MARSHMALLOW_DAEMON" ? __DAEMON__ : ""; }
}
'''.replace("ROOT", json.dumps(str(SHELL))).replace("__DAEMON__", json.dumps(self.DAEMON)))
        (io / "qmldir").write_text("module Quickshell.Io\nProcess 1.0 Process.qml\nStdioCollector 1.0 StdioCollector.qml\nFileView 1.0 FileView.qml\n"
                                  "singleton TestFileStore 1.0 TestFileStore.qml\nsingleton FileViewError 1.0 FileViewError.qml\n")
        for name in ("FileView.qml", "TestFileStore.qml", "FileViewError.qml"):
            shutil.copy2(ROOT / "tests/qml/stubs/Quickshell/Io" / name, io / name)
        (io / "StdioCollector.qml").write_text("import QtQml\nQtObject { property string text: \"\"; signal streamFinished() }\n")
        (io / "Process.qml").write_text('''import QtQml
QtObject {
    property var command: []
    property var environment: ({})
    property bool running: false
    property bool pidReady: true
    property var processId: running ? (pidReady ? 1234 : 0) : null
    property bool failStart: false
    property QtObject stdout
    property int starts: 0
    property var kills: []
    signal exited(int code, int status)
    signal started()
    onRunningChanged: if (running) { starts++; if (failStart) running = false; }
    function output(payload) { stdout.text = payload; stdout.streamFinished(); }
    function finish(code, status) { running = false; exited(code, status); }
    function complete(payload, code, status) { output(payload); finish(code, status); }
    function signal(number) { kills = kills.concat([number]); }
}
''')
        self.warnings = []
        previous = qInstallMessageHandler(lambda kind, context, message: self.warnings.append(message))
        self.addCleanup(lambda: qInstallMessageHandler(previous))
        self.engine = QQmlEngine()
        self.engine.addImportPath(str(imports))
        self.components = []
        self.objects = []
        self.state = self.create("CaptureState.qml")
        self.state.setProperty("available", True)
        self.state.setProperty("outputScreens", self.engine.evaluate('[{name:"DP-1"},{name:"DP-2"}]'))
        self.worker = self.state.findChild(QObject, "captureWorker")
        self.opener = self.state.findChild(QObject, "captureOpener")
        self.results = []
        self.hide_count = 0
        self.state.completed.connect(lambda value: self.results.append(variant(value)))
        self.state.hideRequested.connect(self.record_hide)

    def create(self, filename, initial=None):
        component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(SHELL / filename)))
        self.components.append(component)
        self.assertEqual(component.status(), QQmlComponent.Ready,
                         "\n".join(error.toString() for error in component.errors()))
        obj = component.createWithInitialProperties(initial or {})
        self.assertIsNotNone(obj, "\n".join(error.toString() for error in component.errors()))
        self.objects.append(obj)
        return obj

    def record_hide(self):
        self.hide_count += 1

    def timer(self, name):
        timer = self.state.findChild(QObject, name)
        self.assertIsNotNone(timer)
        timer.setProperty("running", False)
        QMetaObject.invokeMethod(timer, "triggered")
        QTest.qWait(5)

    def start_capture(self, mode="full", seconds=0, pointer=False):
        self.assertTrue(call(self.state, "start", mode, seconds, pointer))
        if seconds:
            self.timer("captureCountdown")
        self.timer("captureSettle")

    def complete(self, value=IMAGE, *, code=0, status=0, raw=None):
        call(self.worker, "complete", raw if raw is not None else json.dumps({"ok": True, "value": value}), code, status)
        QTest.qWait(5)

    def tearDown(self):
        for obj in reversed(self.objects):
            obj.deleteLater()
        for component in self.components:
            component.deleteLater()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.warnings, [])


class CaptureStateTests(CaptureFixture):
    def test_portal_mode_never_reinterprets_legacy_ranges_or_cursor(self):
        self.state.setProperty("portalMode", True)
        self.assertEqual(variant(self.state.property("supportedModes")), ["portal"])
        for mode in ("full", "current", "region", "window"):
            self.assertFalse(call(self.state, "start", mode, 0, False))
        self.assertFalse(call(self.state, "start", "portal", 0, True))
        self.assertEqual(self.hide_count, 0)
        self.start_capture("portal")
        self.assertEqual(variant(self.worker.property("command"))[-1:], ["capture-portal"])

    def test_standalone_panel_output_is_frozen_during_delay(self):
        self.state.setProperty("standaloneMode", True)
        self.state.setProperty("outputName", "DP-1")
        self.assertTrue(call(self.state, "startForOutput", "current", 3, False, "DP-2"))
        self.state.setProperty("outputName", "HDMI-A-1")
        self.timer("captureCountdown")
        self.timer("captureSettle")
        self.assertEqual(variant(self.worker.property("command"))[-4:], ["capture-wayland", "current", "false", "DP-2"])
        self.complete()

    def test_unknown_standalone_output_does_not_hide_surfaces(self):
        self.state.setProperty("standaloneMode", True)
        for output in ("", "DP-1\nDP-2", "x" * 129):
            self.assertFalse(call(self.state, "startForOutput", "current", 0, False, output))
        self.assertEqual(self.hide_count, 0)
        self.assertEqual(self.worker.property("starts"), 0)

    def test_current_monitor_starts_capture(self):
        self.start_capture("current")
        self.assertEqual(variant(self.worker.property("command"))[-3:], ["capture", "current", "false"])
        self.complete()

    def test_delay_waits_and_requests_all_shell_surfaces_to_hide(self):
        self.assertTrue(call(self.state, "start", "window", 3, True))
        self.assertEqual(self.hide_count, 1)
        self.assertEqual(self.state.property("phase"), "waiting")
        self.assertEqual(self.worker.property("starts"), 0)
        self.assertEqual(self.state.property("remainingSeconds"), 3)
        self.timer("captureCountdown")
        self.assertEqual(self.hide_count, 2)
        self.assertEqual(self.state.property("phase"), "settling")
        self.assertEqual(self.worker.property("starts"), 0)
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 1)
        self.assertEqual(variant(self.worker.property("command")),
                         ["python3", str(SHELL / "capture.py"), "capture", "window", "true"])
        self.complete()

    def test_custom_delay_and_cancel_never_start_a_worker_early(self):
        for seconds in (1, 4, 15, 60):
            self.assertTrue(call(self.state, "start", "full", seconds, False))
            self.assertEqual(self.state.property("remainingSeconds"), seconds)
            self.assertEqual(self.state.property("phase"), "waiting")
            self.assertEqual(self.state.findChild(QObject, "captureCountdown").property("interval"), seconds * 1000)
            self.assertEqual(self.worker.property("starts"), 0)
            self.assertTrue(call(self.state, "cancel"))
            self.assertEqual(self.state.property("phase"), "idle")
        self.start_capture("current", 60)
        self.assertEqual(self.worker.property("starts"), 1)
        self.complete()

    def test_duplicate_start_cannot_replace_an_active_job(self):
        self.start_capture("region", 0, False)
        self.assertFalse(call(self.state, "start", "full", 5, True))
        self.assertEqual(self.worker.property("starts"), 1)
        self.assertEqual(self.state.property("mode"), "region")
        self.complete()

    def test_invalid_options_and_unavailable_tool_never_start(self):
        for args in (("command", 0, False), ("full", -1, False), ("full", 61, False), ("full", 3.5, False), ("full", "3", False), ("full", 0, "false")):
            self.assertFalse(call(self.state, "start", *args))
        self.state.setProperty("available", False)
        self.assertFalse(call(self.state, "start", "full", 0, False))
        self.assertEqual(self.hide_count, 0)
        self.assertEqual(self.worker.property("starts"), 0)

    def test_eof_does_not_report_success_before_exit(self):
        self.start_capture()
        call(self.worker, "output", json.dumps({"ok": True, "value": IMAGE}))
        self.assertTrue(self.state.property("busy"))
        self.assertIsNone(variant(self.state.property("lastCapture")))
        call(self.worker, "finish", 0, 0)
        QTest.qWait(5)
        self.assertFalse(self.state.property("busy"))
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)

    def test_exit_waits_for_late_eof(self):
        self.start_capture()
        call(self.worker, "finish", 0, 0)
        QTest.qWait(5)
        self.assertTrue(self.state.property("busy"))
        call(self.worker, "output", json.dumps({"ok": True, "value": IMAGE}))
        self.assertFalse(self.state.property("busy"))
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)

    def test_failed_exit_does_not_accept_success_payload(self):
        self.start_capture()
        self.complete(code=1)
        self.assertFalse(self.results[-1]["ok"])
        self.assertTrue(self.state.property("errorMessage"))
        self.assertIsNone(variant(self.state.property("lastCapture")))

    def test_crash_does_not_accept_success_payload(self):
        self.start_capture()
        self.complete(status=1)
        self.assertFalse(self.results[-1]["ok"])

    def test_error_and_malformed_result_preserve_previous_capture(self):
        self.start_capture()
        self.complete()
        for raw in ("[]", "oops", '{"ok":true,"value":{"file":"/etc/passwd"}}', '{"ok":false,"message":"저장 실패"}'):
            self.start_capture()
            self.complete(raw=raw)
            self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)
            self.assertTrue(self.state.property("errorMessage"))

    def test_session_revocation_cancels_delayed_capture_before_dispatch(self):
        for seconds in (0, 3):
            self.assertTrue(call(self.state, "start", "full", seconds, False))
            self.state.setProperty("sessionAllowed", False)
            self.assertEqual(self.state.property("phase"), "idle")
            self.assertEqual(self.results[-1]["error"], "session-changed")
            self.assertFalse(call(self.state, "start", "full", 0, False))
            self.state.setProperty("sessionAllowed", True)
            self.timer("captureCountdown")
            self.timer("captureSettle")
            self.assertEqual(self.worker.property("starts"), 0)
        self.start_capture()
        self.assertEqual(self.worker.property("starts"), 1)
        self.complete()

    def test_overdue_capture_is_rejected_at_both_timer_boundaries(self):
        for seconds in (0, 3):
            self.assertTrue(call(self.state, "start", "full", seconds, False))
            self.state.setProperty("scheduledAt", 1.0)
            self.timer("captureCountdown" if seconds else "captureSettle")
            self.assertEqual(self.state.property("phase"), "idle")
            self.assertEqual(self.results[-1]["error"], "schedule-expired")
            self.assertEqual(self.worker.property("starts"), 0)

    def test_cancellation_while_waiting_never_starts_process(self):
        call(self.state, "start", "full", 5, False)
        self.assertTrue(call(self.state, "cancel"))
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 0)
        self.assertFalse(self.state.property("busy"))
        self.assertTrue(self.results[-1]["cancelled"])

    def test_active_cancellation_waits_for_helper_cleanup(self):
        self.start_capture("region")
        self.assertTrue(call(self.state, "cancel"))
        self.assertEqual(variant(self.worker.property("kills")), [15])
        self.assertEqual(self.state.property("phase"), "cancelling")
        self.assertFalse(call(self.state, "start", "full", 0, False))
        self.complete(raw='{"ok":false,"cancelled":true}')
        self.assertFalse(self.state.property("busy"))
        self.assertTrue(self.results[-1]["cancelled"])
        self.assertEqual(self.state.property("errorMessage"), "")

    def test_cancel_during_final_settle_never_starts_process(self):
        call(self.state, "start", "window", 3, False)
        self.timer("captureCountdown")
        self.assertEqual(self.state.property("phase"), "settling")
        self.assertTrue(call(self.state, "cancel"))
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 0)
        self.assertFalse(self.state.property("busy"))

    def test_region_escape_is_cancellation(self):
        self.start_capture("region")
        self.complete(raw='{"ok":false,"cancelled":true}')
        self.assertTrue(self.results[-1]["cancelled"])
        self.assertEqual(self.state.property("errorMessage"), "")

    def test_timeout_cancels_then_recovers_after_exit(self):
        self.start_capture("region")
        self.timer("captureDeadline")
        self.assertEqual(variant(self.worker.property("kills")), [15])
        self.timer("captureCancellation")
        self.assertEqual(variant(self.worker.property("kills")), [15, 9])
        self.complete(raw="", code=137, status=1)
        self.assertEqual(self.results[-1]["error"], "timeout")
        self.start_capture()
        self.complete()
        self.assertEqual(self.state.property("errorMessage"), "")

    def test_pending_pid_cancel_and_opener_timeout_do_not_signal_group(self):
        self.worker.setProperty("pidReady", False)
        self.start_capture()
        self.assertTrue(call(self.state, "cancel"))
        self.assertEqual(variant(self.worker.property("kills")), [])
        # Simulate QProcess still alive during startup cancellation.
        self.worker.setProperty("running", True)
        self.timer("captureCancellation")
        self.assertEqual(variant(self.worker.property("kills")), [])
        self.worker.setProperty("pidReady", True)
        self.worker.setProperty("running", True)
        QMetaObject.invokeMethod(self.worker, "started")
        self.assertEqual(variant(self.worker.property("kills")), [9])
        self.complete(raw="", code=137, status=1)
        self.start_capture()
        self.complete()
        self.opener.setProperty("pidReady", False)
        self.assertTrue(call(self.state, "openLastFile"))
        self.timer("captureOpenDeadline")
        self.assertEqual(variant(self.opener.property("kills")), [])
        self.opener.setProperty("pidReady", True)
        self.opener.setProperty("running", True)
        QMetaObject.invokeMethod(self.opener, "started")
        self.assertEqual(variant(self.opener.property("kills")), [9])
        call(self.opener, "finish", 137, 1)
        QTest.qWait(5)
        self.assertFalse(self.state.property("opening"))

    def test_late_failed_capture_and_opener_rearm_launch_watchdogs(self):
        self.start_capture()
        self.timer("captureLaunchCheck")
        self.worker.setProperty("running", False)
        self.assertTrue(self.state.findChild(QObject, "captureLaunchCheck").property("running"))
        self.timer("captureLaunchCheck")
        self.assertFalse(self.state.property("busy"))
        self.start_capture()
        self.complete()
        self.assertTrue(call(self.state, "openLastFile"))
        self.timer("captureOpenLaunchCheck")
        self.opener.setProperty("running", False)
        self.assertTrue(self.state.findChild(QObject, "captureOpenLaunchCheck").property("running"))
        self.timer("captureOpenLaunchCheck")
        self.assertFalse(self.state.property("opening"))

    def test_failed_start_releases_busy_and_can_retry(self):
        self.worker.setProperty("failStart", True)
        self.start_capture()
        self.timer("captureLaunchCheck")
        self.assertFalse(self.state.property("busy"))
        self.assertTrue(self.state.property("errorMessage"))
        self.worker.setProperty("failStart", False)
        self.start_capture()
        self.complete()

    def test_success_arriving_during_cancel_is_not_lost(self):
        self.start_capture()
        call(self.state, "cancel")
        self.complete()
        self.assertTrue(self.results[-1]["ok"])
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)

    def test_cancel_after_exit_preserves_success_from_late_stdout(self):
        self.start_capture("region")
        call(self.worker, "finish", 0, 0)
        QTest.qWait(5)
        self.assertTrue(call(self.state, "cancel"))
        self.assertTrue(self.state.property("busy"))
        self.assertEqual(variant(self.worker.property("kills")), [])
        call(self.worker, "output", json.dumps({"ok": True, "value": IMAGE}))
        self.assertFalse(self.state.property("busy"))
        self.assertTrue(self.results[-1]["ok"])
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)

    def test_exit_drain_is_not_cut_short_by_launch_or_cancel_timers(self):
        self.start_capture()
        call(self.state, "cancel")
        call(self.worker, "finish", 0, 0)
        QTest.qWait(5)
        self.timer("captureLaunchCheck")
        self.timer("captureCancellation")
        self.assertTrue(self.state.property("busy"))
        self.assertEqual(variant(self.worker.property("kills")), [15])
        call(self.worker, "output", json.dumps({"ok": True, "value": IMAGE}))
        self.assertTrue(self.results[-1]["ok"])

    def test_exited_process_does_not_time_out_while_stdout_is_draining(self):
        self.start_capture()
        call(self.worker, "finish", 0, 0)
        QTest.qWait(5)
        self.assertFalse(self.state.findChild(QObject, "captureDeadline").property("running"))
        self.timer("captureDeadline")
        self.assertFalse(self.state.property("timedOut"))
        call(self.worker, "output", json.dumps({"ok": True, "value": IMAGE}))
        self.assertTrue(self.results[-1]["ok"])

    def test_missing_stdout_after_exit_has_bounded_recovery_and_retry(self):
        self.start_capture()
        call(self.worker, "finish", 0, 0)
        QTest.qWait(5)
        self.timer("captureResultDrain")
        self.assertFalse(self.state.property("busy"))
        self.assertFalse(self.results[-1]["ok"])
        self.assertTrue(self.state.property("errorMessage"))
        old_ticket = self.state.property("serial")
        self.start_capture()
        # A queued completion from the old operation must not finish this one.
        call(self.state, "finish", old_ticket, 0, 0)
        self.assertTrue(self.state.property("busy"))
        self.complete()
        self.assertTrue(self.results[-1]["ok"])

    def test_cancelled_exit_without_stdout_does_not_stay_busy(self):
        self.start_capture("region")
        call(self.worker, "finish", 0, 0)
        QTest.qWait(5)
        call(self.state, "cancel")
        self.timer("captureResultDrain")
        self.assertFalse(self.state.property("busy"))
        self.assertTrue(self.results[-1]["cancelled"])
        self.assertEqual(self.state.property("errorMessage"), "")
        self.start_capture()
        self.complete()

    def test_result_opening_sends_exact_path_and_serializes(self):
        self.start_capture()
        self.complete()
        self.assertTrue(call(self.state, "openLastFile"))
        self.assertEqual(variant(self.opener.property("command")),
                         ["python3", str(SHELL / "capture.py"), "open-path", "file", IMAGE["path"]])
        self.assertFalse(call(self.state, "openLastFolder"))
        call(self.opener, "complete", '{"ok":true,"value":null}', 0, 0)
        QTest.qWait(5)
        self.assertFalse(self.state.property("opening"))
        self.assertEqual(self.state.property("statusText"), "열기 요청을 전달했습니다.")
        self.assertTrue(call(self.state, "openLastFolder"))
        call(self.opener, "complete", '{"ok":false,"message":"파일이 없습니다."}', 1, 0)
        QTest.qWait(5)
        self.assertEqual(self.state.property("errorMessage"), "파일이 없습니다.")
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)

    def test_mark_preview_and_save_use_shared_lease_and_new_path(self):
        self.start_capture()
        self.complete()
        self.assertTrue(call(self.state, "previewMark", IMAGE["path"], {"ticket": 1}))
        self.assertEqual(variant(self.opener.property("command"))[-3:],
                         ["edit-copy", IMAGE["path"], "mark-preview"])
        self.assertFalse(call(self.state, "copyLastImage"))
        preview = {"width": 800, "height": 400, "png": "iVBORw0KGgo=", "token": "a" * 64}
        call(self.opener, "complete", json.dumps({"ok": True, "value": preview}), 0, 0)
        QTest.qWait(5)
        self.assertEqual(variant(self.state.property("recentCaptures")), [IMAGE])
        self.assertFalse(call(self.state, "saveMark", IMAGE["path"], "redact", ["0", "0", "801", "1"], preview, {"ticket": 1}))
        self.assertTrue(call(self.state, "saveMark", IMAGE["path"], "redact", ["0", "0", "800", "400"], preview, {"ticket": 1}))
        self.assertEqual(variant(self.opener.property("command"))[-5:],
                         ["edit-copy", IMAGE["path"], "redact", "0,0,800,400", "a" * 64])
        file = "marshmallow-20261205-123456-redact-new.png"
        edited = {**IMAGE, "file": file, "path": IMAGE["folder"] + "/" + file}
        call(self.opener, "complete", json.dumps({"ok": True, "value": edited}), 0, 0)
        QTest.qWait(5)
        self.assertEqual(variant(self.state.property("recentCaptures")), [edited, IMAGE])

    def test_edit_result_uses_shared_action_and_remembers_only_new_valid_copy(self):
        self.start_capture()
        self.complete()
        self.assertFalse(call(self.state, "editCapture", "/tmp/missing.png", "rotate-left"))
        self.assertFalse(call(self.state, "editCapture", IMAGE["path"], "unknown"))
        self.assertTrue(call(self.state, "editCapture", IMAGE["path"], "rotate-left"))
        self.assertTrue(self.state.property("editingImage"))
        self.assertEqual(variant(self.opener.property("command"))[-3:],
                         ["edit-copy", IMAGE["path"], "rotate-left"])
        self.assertFalse(call(self.state, "copyLastImage"))
        self.assertFalse(call(self.state, "clearRecent"))
        file = "marshmallow-20261205-123456-rotate-left-new.png"
        edited = {**IMAGE, "file": file, "path": IMAGE["folder"] + "/" + file}
        call(self.opener, "complete", json.dumps({"ok": True, "value": edited}), 0, 0)
        QTest.qWait(5)
        self.assertEqual(variant(self.state.property("recentCaptures")), [edited, IMAGE])
        self.assertFalse(self.state.property("editingImage"))
        self.assertTrue(call(self.state, "editCapture", IMAGE["path"], "rotate-right"))
        call(self.opener, "complete", json.dumps({"ok": True, "value": IMAGE}), 0, 0)
        QTest.qWait(5)
        self.assertEqual(variant(self.state.property("recentCaptures")), [edited, IMAGE])
        self.assertIn("확인하지 못", self.state.property("errorMessage"))

    def test_history_preserves_previous_results_and_rejects_expired_selection(self):
        images = []
        for index in range(10):
            file = f"marshmallow-20261205-123456-{index}.png"
            image = {**IMAGE, "file": file, "path": IMAGE["folder"] + "/" + file}
            self.start_capture()
            self.complete(image)
            images.append(image)
        self.assertEqual(variant(self.state.property("recentCaptures")), images[-1:-9:-1])
        self.assertEqual(variant(self.state.property("lastCapture")), images[-1])
        self.start_capture()
        self.complete(raw='{"ok":false,"message":"저장 실패"}', code=1)
        self.assertEqual(variant(self.state.property("recentCaptures")), images[-1:-9:-1])
        self.assertFalse(call(self.state, "openCapture", "file", images[0]["path"]))
        self.assertFalse(call(self.state, "copyCapturePath", images[0]["path"]))
        self.assertTrue(call(self.state, "openCapture", "file", images[2]["path"]))
        self.assertEqual(variant(self.opener.property("command"))[-3:], ["open-path", "file", images[2]["path"]])
        self.assertFalse(call(self.state, "clearRecent"))
        call(self.opener, "complete", '{"ok":true}', 0, 0)
        QTest.qWait(5)
        self.assertTrue(call(self.state, "clearRecent"))
        self.assertEqual(variant(self.state.property("recentCaptures")), [])
        self.assertIsNone(variant(self.state.property("lastCapture")))
        self.assertFalse(call(self.state, "copyCaptureImage", images[2]["path"]))

    def test_forget_one_capture_does_not_affect_other_records_or_busy_action(self):
        self.start_capture()
        self.complete()
        file = "marshmallow-20261205-123456-new.png"
        newer = {**IMAGE, "file": file, "path": IMAGE["folder"] + "/" + file}
        self.start_capture()
        self.complete(newer)
        self.assertTrue(call(self.state, "openLastFile"))
        self.assertFalse(call(self.state, "forgetRecent", IMAGE["path"]))
        call(self.opener, "complete", '{"ok":true}', 0, 0)
        QTest.qWait(5)
        self.assertFalse(call(self.state, "forgetRecent", "unknown"))
        self.assertTrue(call(self.state, "forgetRecent", IMAGE["path"]))
        self.assertEqual(variant(self.state.property("recentCaptures")), [newer])
        self.assertFalse(call(self.state, "copyCaptureImage", IMAGE["path"]))
        self.assertTrue(call(self.state, "forgetRecent", newer["path"]))
        self.assertIsNone(variant(self.state.property("lastCapture")))

    def test_copy_path_uses_system_clipboard_property(self):
        self.assertFalse(call(self.state, "copyLastPath"))
        self.start_capture()
        self.complete()
        self.assertTrue(call(self.state, "copyLastPath"))
        component = QQmlComponent(self.engine)
        component.setData(b'import QtQml\nimport Quickshell\nQtObject { property string copied: Quickshell.clipboardText }', QUrl())
        obj = component.create()
        self.assertEqual(obj.property("copied"), IMAGE["path"])
        obj.deleteLater()
        component.deleteLater()

    def test_opener_launch_check_preserves_success_after_exit_before_eof(self):
        self.start_capture()
        self.complete()
        call(self.state, "openLastFile")
        call(self.opener, "finish", 0, 0)
        QTest.qWait(5)
        self.timer("captureOpenLaunchCheck")
        self.assertTrue(self.state.property("opening"))
        self.assertEqual(self.state.property("errorMessage"), "")
        call(self.opener, "output", '{"ok":true,"value":null}')
        self.assertFalse(self.state.property("opening"))
        self.assertEqual(self.state.property("statusText"), "열기 요청을 전달했습니다.")

    def test_opener_deadline_after_exit_preserves_late_stdout(self):
        self.start_capture()
        self.complete()
        self.assertTrue(call(self.state, "openLastFile"))
        call(self.opener, "finish", 0, 0)
        self.timer("captureOpenDeadline")
        self.assertTrue(self.state.property("opening"))
        self.assertEqual(variant(self.opener.property("kills")), [])
        call(self.opener, "output", '{"ok":true}')
        self.assertFalse(self.state.property("opening"))
        self.assertEqual(self.state.property("statusText"), "열기 요청을 전달했습니다.")

    def test_duplicate_capture_callbacks_preserve_first_evidence(self):
        self.start_capture()
        call(self.worker, "output", json.dumps({"ok": True, "value": IMAGE}))
        call(self.worker, "output", '{"ok":false}')
        call(self.worker, "finish", 0, 0)
        call(self.worker, "finish", 1, 1)
        QTest.qWait(10)
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)
        self.assertEqual(self.state.property("errorMessage"), "")

    def test_opener_failed_start_is_still_detected_and_can_retry(self):
        self.start_capture()
        self.complete()
        self.opener.setProperty("failStart", True)
        call(self.state, "openLastFile")
        self.timer("captureOpenLaunchCheck")
        self.assertFalse(self.state.property("opening"))
        self.assertTrue(self.state.property("errorMessage"))
        self.opener.setProperty("failStart", False)
        self.assertTrue(call(self.state, "openLastFile"))
        call(self.opener, "complete", '{"ok":true}', 0, 0)
        QTest.qWait(5)
        self.assertFalse(self.state.property("opening"))
        self.assertEqual(self.state.property("errorMessage"), "")

    def test_opener_exit_without_eof_has_bounded_wait(self):
        self.start_capture()
        self.complete()
        call(self.state, "openLastFile")
        call(self.opener, "finish", 0, 0)
        QTest.qWait(5)
        self.timer("captureOpenLaunchCheck")
        self.assertTrue(self.state.property("opening"))
        self.timer("captureOpenResultDrain")
        self.assertFalse(self.state.property("opening"))
        self.assertTrue(self.state.property("errorMessage"))
        self.assertEqual(variant(self.opener.property("kills")), [])
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)
        self.assertTrue(call(self.state, "openLastFolder"))
        call(self.opener, "complete", '{"ok":true}', 0, 0)
        QTest.qWait(5)
        self.assertFalse(self.state.property("opening"))

    def test_opener_timeout_does_not_accept_late_success(self):
        self.start_capture()
        self.complete()
        self.assertTrue(call(self.state, "copyLastImage"))
        self.timer("captureOpenDeadline")
        call(self.opener, "output", '{"ok":true}')
        self.assertTrue(self.state.property("opening"))
        call(self.opener, "finish", 0, 0)
        QTest.qWait(5)
        self.assertFalse(self.state.property("opening"))
        self.assertIn("초과", self.state.property("errorMessage"))
        self.assertEqual(self.state.property("statusText"), "")
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)
        self.start_capture()
        self.complete()

    def test_open_failure_replaces_previous_success_feedback(self):
        self.start_capture()
        self.complete()
        self.assertTrue(call(self.state, "openLastFile"))
        self.assertEqual(self.state.property("statusText"), "열기 요청을 보내고 있습니다.")
        call(self.opener, "complete", '{"ok":false,"message":"파일이 없습니다."}', 1, 0)
        QTest.qWait(5)
        self.assertEqual(self.state.property("statusText"), "")
        self.assertEqual(self.state.property("errorMessage"), "파일이 없습니다.")
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)

    def test_opener_timeout_cannot_replace_still_running_job(self):
        self.start_capture()
        self.complete()
        call(self.state, "openLastFile")
        self.timer("captureOpenDeadline")
        self.assertEqual(variant(self.opener.property("kills")), [9])
        self.assertTrue(self.state.property("opening"))
        self.assertFalse(call(self.state, "openLastFolder"))
        self.assertFalse(call(self.state, "start", "full", 0, False))
        self.assertFalse(call(self.state, "clearRecent"))
        self.assertFalse(call(self.state, "copyLastPath"))
        call(self.opener, "finish", 137, 1)
        QTest.qWait(5)
        self.assertFalse(self.state.property("opening"))
        self.assertIn("초과", self.state.property("errorMessage"))
        self.assertTrue(call(self.state, "openLastFolder"))
        call(self.opener, "complete", '{"ok":true}', 0, 0)
        QTest.qWait(5)


class DaemonCaptureTests(CaptureFixture):
    DAEMON = "/opt/marshmallow/bin/marshmallow-daemon"

    def test_standalone_capture_and_result_actions_use_the_daemon(self):
        self.state.setProperty("standaloneMode", True)
        self.state.setProperty("outputName", "DP-2")
        self.assertTrue(call(self.state, "startForOutput", "current", 0, False, "DP-2"))
        self.timer("captureSettle")
        self.assertEqual(variant(self.worker.property("command")),
                         [self.DAEMON, "--capture", "capture-wayland", "current", "false", "DP-2"])
        self.complete()
        self.assertTrue(call(self.state, "openLastFile"))
        self.assertEqual(variant(self.opener.property("command")),
                         [self.DAEMON, "--capture", "open-path", "file", IMAGE["path"]])

    def test_portal_capture_uses_the_daemon(self):
        self.state.setProperty("portalMode", True)
        self.start_capture("portal")
        self.assertEqual(variant(self.worker.property("command")),
                         [self.DAEMON, "--capture", "capture-portal"])
        self.complete()


class CaptureSurfaceTests(CaptureFixture):
    def surface(self, **properties):
        return self.create("CaptureSurface.qml", {"captureState": self.state, **properties})

    def test_every_output_must_be_ready(self):
        first = self.surface(panelVisible=True)
        second = self.surface(dockVisible=True)
        call(self.state, "start", "full", 0, False)
        first.setProperty("panelVisible", False)
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 0)
        self.assertEqual(self.state.property("phase"), "settling")
        second.setProperty("dockVisible", False)
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 1)
        self.complete()

    def test_slow_real_qt_close_outlasts_old_fixed_delay(self):
        component = QQmlComponent(self.engine)
        component.setData(b'''import QtQuick
Item {
    id: output
    required property var captureState
    property bool panelOpen: true
    property real reveal: panelOpen ? 1 : 0
    Behavior on reveal { NumberAnimation { duration: 1100 } }
    CaptureSurface {
        captureState: output.captureState
        panelVisible: output.panelOpen || output.reveal !== 0
    }
}''', QUrl.fromLocalFile(str(SHELL / "CaptureAnimationFixture.qml")))
        self.components.append(component)
        self.assertEqual(component.status(), QQmlComponent.Ready,
                         "\n".join(error.toString() for error in component.errors()))
        output = component.createWithInitialProperties({"captureState": self.state})
        self.assertIsNotNone(output)
        self.objects.append(output)
        self.state.hideRequested.connect(lambda: output.setProperty("panelOpen", False))
        call(self.state, "start", "window", 0, False)
        QTest.qWait(700)
        self.assertGreater(output.property("reveal"), 0)
        self.assertEqual(self.worker.property("starts"), 0)
        QTest.qWait(550)
        self.assertEqual(output.property("reveal"), 0)
        self.assertEqual(self.worker.property("starts"), 1)
        self.complete()

    def test_reopening_during_final_frames_restarts_readiness_wait(self):
        output = self.surface()
        call(self.state, "start", "full", 0, False)
        QTest.qWait(25)
        output.setProperty("panelVisible", True)
        QTest.qWait(100)
        self.assertEqual(self.worker.property("starts"), 0)
        output.setProperty("panelVisible", False)
        QTest.qWait(25)
        self.assertEqual(self.worker.property("starts"), 0)
        QTest.qWait(80)
        self.assertEqual(self.worker.property("starts"), 1)
        self.complete()

    def test_focus_release_and_island_collapse_are_part_of_readiness(self):
        output = self.surface(focusHeld=True, islandExpanded=True, islandResizing=True)
        call(self.state, "start", "window", 0, False)
        output.setProperty("islandExpanded", False)
        output.setProperty("focusReturning", True)
        output.setProperty("focusHeld", False)
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 0)
        output.setProperty("islandResizing", False)
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 0)
        output.setProperty("focusReturning", False)
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 1)
        self.complete()

    def test_removing_unready_display_releases_wait(self):
        self.surface()
        removed = self.surface(panelVisible=True)
        call(self.state, "start", "full", 0, False)
        self.assertEqual(self.worker.property("starts"), 0)
        self.objects.remove(removed)
        removed.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(len(variant(self.state.property("surfaces"))), 1)
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 1)
        self.complete()

    def test_attaching_output_during_settle_hides_and_waits_for_it(self):
        self.surface()
        call(self.state, "start", "full", 0, False)
        added = self.surface(panelVisible=True)
        self.assertEqual(self.hide_count, 2)
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 0)
        added.setProperty("panelVisible", False)
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 1)
        self.complete()

    def test_preparation_timeout_preserves_result_and_can_retry(self):
        self.start_capture()
        self.complete()
        output = self.surface(panelVisible=True)
        call(self.state, "start", "full", 0, False)
        self.timer("capturePreparationDeadline")
        self.assertFalse(self.state.property("busy"))
        self.assertEqual(self.results[-1]["error"], "surface-timeout")
        self.assertEqual(self.worker.property("starts"), 1)
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)
        output.setProperty("panelVisible", False)
        self.start_capture()
        self.complete()
        self.assertEqual(self.state.property("errorMessage"), "")

    def test_cancel_during_surface_wait_never_starts_late_capture(self):
        output = self.surface(panelVisible=True)
        call(self.state, "start", "full", 0, False)
        self.assertTrue(call(self.state, "cancel"))
        output.setProperty("panelVisible", False)
        self.timer("captureSettle")
        self.timer("capturePreparationDeadline")
        self.assertEqual(self.worker.property("starts"), 0)
        self.assertTrue(self.results[-1]["cancelled"])
        self.assertFalse(self.state.property("busy"))
        self.start_capture()
        self.complete()

    def test_participant_rebinds_without_leaving_old_blocker(self):
        output = self.surface(panelVisible=True)
        other = self.create("CaptureState.qml", {"available": True})
        output.setProperty("captureState", other)
        self.assertEqual(len(variant(self.state.property("surfaces"))), 0)
        self.assertEqual(len(variant(other.property("surfaces"))), 1)
        output.setProperty("captureState", None)
        self.assertEqual(len(variant(other.property("surfaces"))), 0)
        output.setProperty("captureState", self.state)
        self.assertEqual(len(variant(self.state.property("surfaces"))), 1)


class CapturePanelTests(CaptureFixture):
    def setUp(self):
        super().setUp()
        component = QQmlComponent(self.engine)
        component.setData(b'''import QtQuick
QtObject {
    property color card: "#fff0f0"
    property color paper: "#fff8f8"
    property color tint: "#f5d1d8"
    property color stroke: "#e1bbc3"
    property color pressed: "#eec4cc"
    property color hover: "#fbe9ec"
    property color berry: "#934358"
    property color secondary: "#7b5d66"
    property color ink: "#493239"
    property bool isDark: false
    property bool motionEnabled: false
    property bool fades: false
    property real motionStrength: 1
    property real travel: 0
    property int radius: 16
    property string fontFamily: "sans"
    property var typeScale: ({caption: 13, control: 15, body: 16})
    function fontAxes(weight) { return {}; }
    function duration(ms) { return 0; }
}''', QUrl())
        self.theme = component.create()
        self.assertIsNotNone(self.theme)
        self.components.append(component)
        self.objects.append(self.theme)
        self.window = QQuickWindow()
        self.window.resize(300, 240)
        self.panel = self.create("CapturePanel.qml", {"theme": self.theme, "captureState": self.state})
        self.panel.setParentItem(self.window.contentItem())
        self.panel.setSize(self.window.size())
        self.window.show()
        self.window.requestActivate()
        QTest.qWait(30)
        self.scroller = self.panel.findChild(QObject, "captureScroller")

    def tearDown(self):
        self.panel.setParentItem(None)
        self.window.close()
        self.window.deleteLater()
        super().tearDown()

    def button(self, name):
        def find(item):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                match = find(child)
                if match is not None:
                    return match
            return None
        obj = find(self.panel)
        self.assertIsNotNone(obj, name)
        return obj

    def click(self, name):
        # Visibility/text changes schedule a polish pass before geometry settles.
        QTest.qWait(40)
        button = self.button(name)
        point = button.mapToItem(self.panel, QPointF(0, 0))
        desired = self.scroller.property("contentY") + point.y() - 20
        maximum = max(0, self.scroller.property("contentHeight") - self.scroller.property("height"))
        self.scroller.setProperty("contentY", max(0, min(desired, maximum)))
        QTest.qWait(30)
        point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.NoModifier, point)
        QTest.qWait(5)

    def test_narrow_panel_options_and_touch_targets(self):
        for name in ("captureMode_full", "captureMode_current", "captureMode_region", "captureMode_window", "captureDelay_0", "captureDelay_3", "captureDelay_5", "capturePointer", "captureStart"):
            button = self.button(name)
            self.assertGreaterEqual(button.width(), 48)
            self.assertGreaterEqual(button.height(), 48)
            point = button.mapToItem(self.panel, QPointF(0, 0))
            self.assertGreaterEqual(point.x(), 0)
            self.assertLessEqual(point.x() + button.width(), self.panel.width() + 0.1)
        self.assertEqual(self.button("captureMode_current").property("text"), "현재 화면")
        self.click("captureMode_current")
        self.click("captureDelay_3")
        self.click("capturePointer")
        self.click("captureStart")
        self.assertEqual(self.state.property("mode"), "current")
        self.assertEqual(self.state.property("delaySeconds"), 3)
        self.assertTrue(self.state.property("includePointer"))
        self.assertEqual(self.hide_count, 1)
        self.assertTrue(self.state.property("busy"))
        call(self.state, "cancel")

    def test_custom_delay_field_accepts_keyboard_and_preset_recovers_invalid_input(self):
        field = self.button("captureCustomDelay")
        self.assertGreaterEqual(field.width(), 48)
        self.assertGreaterEqual(field.height(), 48)
        def type_delay(value):
            field.forceActiveFocus(Qt.TabFocusReason)
            QTest.keyClick(self.window, Qt.Key_A, Qt.ControlModifier)
            QTest.keyClick(self.window, Qt.Key_Backspace)
            for character in value:
                QTest.keyClick(self.window, getattr(Qt, "Key_" + character))
            QTest.qWait(10)
        for bad in ("", "61", "123"):
            type_delay(bad)
            self.assertFalse(self.button("captureStart").isEnabled())
            self.assertTrue(self.button("captureDelayError").isVisible())
        self.click("captureDelay_5")
        self.assertEqual(field.property("text"), "5")
        self.assertTrue(self.button("captureStart").isEnabled())
        type_delay("17")
        self.assertEqual(self.panel.property("requestedDelay"), 17)
        self.assertEqual(self.state.property("delaySeconds"), 5, "typing does not publish intermediate digits")
        self.assertFalse(self.button("captureDelay_5").property("accent"))
        self.click("captureStart")
        self.assertEqual(self.state.property("delaySeconds"), 17)
        self.assertGreater(self.state.property("remainingSeconds"), 0)
        self.assertLessEqual(self.state.property("remainingSeconds"), 17)
        self.assertFalse(field.isEnabled())
        self.assertEqual(self.worker.property("starts"), 0)
        call(self.state, "cancel")
        self.state.setProperty("delaySeconds", 30)
        self.assertEqual(field.property("text"), "30")
        type_delay("61")
        self.panel.setVisible(False)
        self.panel.setVisible(True)
        self.assertEqual(field.property("text"), "30")
        self.assertTrue(self.button("captureStart").isEnabled())

    def test_keyboard_focus_scrolls_to_lower_controls(self):
        first = self.button("captureMode_full")
        first.forceActiveFocus(Qt.TabFocusReason)
        reached = False
        for _ in range(16):
            QTest.keyClick(self.window, Qt.Key_Tab)
            QTest.qWait(5)
            focused = self.window.activeFocusItem()
            if focused and focused.objectName() == "captureStart":
                point = focused.mapToItem(self.panel, QPointF(0, 0))
                self.assertGreaterEqual(point.y(), -0.1)
                self.assertLessEqual(point.y() + focused.height(), self.panel.height() + 0.1)
                reached = True
                QTest.keyClick(self.window, Qt.Key_Space)
                break
        self.assertTrue(reached)
        self.assertEqual(self.hide_count, 1)
        call(self.state, "cancel")

    def test_recent_result_remains_accessible_after_failure(self):
        self.start_capture()
        self.complete()
        self.start_capture()
        self.complete(raw='{"ok":false,"message":"저장 실패"}', code=1)
        self.assertTrue(self.button("captureResult_copy").isVisible())
        self.click("captureResult_copy")
        self.assertIn("복사", self.state.property("statusText"))

    def test_recent_history_selection_targets_older_image_and_keeps_latest(self):
        self.start_capture()
        self.complete()
        file = "marshmallow-20261205-123456-new.png"
        newer = {**IMAGE, "file": file, "path": IMAGE["folder"] + "/" + file}
        self.start_capture()
        self.complete(newer)
        self.click("captureHistoryToggle")
        old = self.button("captureHistory_1")
        self.assertGreaterEqual(old.width(), 48)
        self.assertGreaterEqual(old.height(), 48)
        self.click("captureHistory_1")
        self.assertEqual(self.panel.property("selectedPath"), IMAGE["path"])
        self.click("captureResult_image")
        self.assertEqual(variant(self.opener.property("command"))[-2:], ["copy-image", IMAGE["path"]])
        self.assertEqual(variant(self.state.property("lastCapture")), newer)
        call(self.opener, "complete", '{"ok":true}', 0, 0)
        QTest.qWait(5)
        self.click("captureClearHistory")
        self.assertEqual(variant(self.state.property("recentCaptures")), [])
        self.assertFalse(self.button("captureResult_copy").isVisible())

    def test_selective_forget_and_stale_latest_press(self):
        self.start_capture()
        self.complete()
        file = "marshmallow-20261205-123456-new.png"
        newer = {**IMAGE, "file": file, "path": IMAGE["folder"] + "/" + file}
        copy = self.button("captureResult_image")
        copy.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyPress(self.window, Qt.Key_Space)
        self.assertTrue(copy.property("pressed"))
        call(self.state, "presentResult", {"ok": True, "value": newer})
        QTest.keyRelease(self.window, Qt.Key_Space)
        QTest.qWait(10)
        self.assertFalse(self.state.property("opening"))
        self.assertIn("바뀌었습니다", self.panel.property("resultNotice"))
        self.click("captureHistoryToggle")
        self.click("captureHistory_1")
        forget = self.button("captureForgetSelected")
        self.assertGreaterEqual(forget.width(), 48)
        self.assertGreaterEqual(forget.height(), 48)
        forget.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Space)
        QTest.qWait(20)
        self.assertEqual(variant(self.state.property("recentCaptures")), [newer])
        self.assertEqual(self.panel.property("selectedPath"), IMAGE["path"])
        self.assertFalse(self.button("captureResult_image").isEnabled())
        self.assertEqual(self.window.activeFocusItem().objectName(), "captureHistoryToggle")
        self.click("captureLatest")
        self.assertEqual(self.panel.property("selectedPath"), "")
        self.assertTrue(self.button("captureResult_image").isEnabled())
        self.click("captureForgetSelected")
        self.assertEqual(variant(self.state.property("recentCaptures")), [])
        self.assertFalse(self.button("captureResult_image").isVisible())

    def test_result_activation_without_pointer_press_uses_current_selection(self):
        self.start_capture()
        self.complete()
        button = self.button("captureResult_image")
        self.assertTrue(QMetaObject.invokeMethod(button, "clicked"))
        self.assertEqual(variant(self.opener.property("command"))[-2:],
                         ["copy-image", IMAGE["path"]])

    def test_mark_drag_rejects_resize_and_only_saves_a_completed_selection(self):
        self.start_capture()
        self.complete()
        self.click("captureMarkOpen")
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(b"\x00" + b"\xff\x00\x00" * 2)) + chunk(b"IEND", b""))
        preview = {"width":800,"height":400,"png":base64.b64encode(png).decode("ascii"),"token":"a"*64}
        call(self.opener,"complete",json.dumps({"ok":True,"value":preview}),0,0)
        for _ in range(100):
            if self.panel.property("markPreviewReady"):
                break
            QTest.qWait(10)
        image = self.button("captureMarkImage")
        save = self.button("captureMarkSave")
        self.assertTrue(self.panel.property("markPreviewReady"), "actual image decode must complete")
        self.assertGreater(image.width(), 0)
        self.assertGreater(image.height(), 0)
        self.assertTrue(call(self.panel,"beginMarkDrag",10,10))
        self.assertTrue(call(self.panel,"moveMarkDrag",30,30))
        self.assertFalse(save.isEnabled())
        self.assertFalse(call(self.panel,"saveMark"))
        self.panel.setWidth(240)
        QTest.qWait(40)
        self.assertIsNone(variant(self.panel.property("markDrag")))
        self.assertFalse(call(self.panel,"endMarkDrag",30,30))
        self.assertIsNone(variant(self.panel.property("markedRect")))
        self.assertFalse(save.isEnabled())
        self.assertTrue(call(self.panel,"beginMarkDrag",10,10))
        self.assertTrue(call(self.panel,"endMarkDrag",30,30))
        self.assertTrue(save.isEnabled())
        self.assertTrue(call(self.panel,"saveMark"))
        self.assertIn("redact", variant(self.opener.property("command")))
        call(self.opener,"complete",'{"ok":false,"message":"fixture"}',1,0)

    def test_mark_preview_does_not_reappear_after_panel_closes(self):
        self.start_capture()
        self.complete()
        self.click("captureMarkOpen")
        self.assertEqual(variant(self.opener.property("command"))[-3:],
                         ["edit-copy", IMAGE["path"], "mark-preview"])
        self.panel.setVisible(False)
        preview = {"width": 800, "height": 400, "png": "iVBORw0KGgo=", "token": "a" * 64}
        call(self.opener, "complete", json.dumps({"ok": True, "value": preview}), 0, 0)
        QTest.qWait(5)
        self.panel.setVisible(True)
        QTest.qWait(5)
        self.assertIsNone(variant(self.panel.property("markPreview")))
        self.assertFalse(self.panel.property("markPreviewReady"))
        self.assertFalse(self.button("captureMarkSave").isVisible())

    def test_capture_edit_button_uses_selected_result_and_keyboard(self):
        self.start_capture()
        self.complete()
        button = self.button("captureEdit_crop-square")
        self.assertTrue(button.isVisible())
        self.assertGreaterEqual(button.width(), 48)
        self.assertGreaterEqual(button.height(), 48)
        button.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Return)
        QTest.qWait(5)
        self.assertEqual(variant(self.opener.property("command"))[-3:],
                         ["edit-copy", IMAGE["path"], "crop-square"])
        call(self.opener, "complete", '{"ok":false,"message":"편집 실패"}', 1, 0)
        QTest.qWait(5)
        self.assertEqual(variant(self.state.property("lastCapture")), IMAGE)

    def test_copy_image_button_has_a_touch_target_and_keyboard_action(self):
        self.assertFalse(call(self.state, "copyLastImage"))
        self.start_capture()
        self.complete()
        QTest.qWait(30)
        button = self.button("captureResult_image")
        self.assertGreaterEqual(button.width(), 48)
        self.assertGreaterEqual(button.height(), 48)
        button.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Space)
        self.assertTrue(self.state.property("copyingImage"))
        self.assertFalse(button.isEnabled())
        self.assertFalse(call(self.state, "copyLastPath"))
        self.assertEqual(variant(self.opener.property("command"))[-2:], ["copy-image", IMAGE["path"]])
        call(self.opener, "complete", '{"ok":false,"message":"클립보드 오류"}', 1, 0)
        QTest.qWait(10)
        self.assertFalse(self.state.property("copyingImage"))
        self.assertEqual(self.state.property("errorMessage"), "클립보드 오류")
        self.click("captureResult_image")
        call(self.opener, "complete", '{"ok":true}', 0, 0)
        QTest.qWait(10)
        self.assertEqual(self.state.property("statusText"), "이미지를 복사했습니다.")
        self.assertEqual(self.state.property("errorMessage"), "")

    def test_closing_panel_does_not_cancel_shared_capture(self):
        self.start_capture("region")
        self.panel.setVisible(False)
        self.assertTrue(self.state.property("busy"))
        self.assertEqual(variant(self.worker.property("kills")), [])
        self.complete()
        self.panel.setVisible(True)
        self.assertTrue(self.button("captureResult_file").isVisible())

    def test_cancel_button_stops_wait_and_unavailable_start_is_disabled(self):
        call(self.state, "start", "full", 5, False)
        QTest.qWait(5)
        self.click("captureCancel")
        self.assertFalse(self.state.property("busy"))
        self.state.setProperty("available", False)
        self.assertFalse(self.button("captureStart").isEnabled())

    def recheck_worker(self):
        probe = self.panel.findChild(QObject, "captureRecheckProbe")
        self.assertIsNotNone(probe)
        worker = probe.findChild(QObject, "bridgeWorker")
        self.assertIsNotNone(worker)
        return worker

    def test_missing_tools_offer_a_live_recheck_instead_of_a_restart(self):
        self.state.setProperty("available", False)
        QTest.qWait(30)
        self.assertNotIn("다시 여세요", self.button("captureUnavailable").property("text"))
        self.assertTrue(self.button("captureRecheck").isVisible())
        self.assertFalse(self.button("captureStart").isEnabled())
        worker = self.recheck_worker()
        self.click("captureRecheck")
        self.assertEqual(variant(worker.property("command"))[-1], "capture-check")
        self.assertFalse(self.button("captureRecheck").isEnabled(), "one check at a time")
        call(worker, "complete", '{"ok":true,"value":{"capture":false}}', 0, 0)
        QTest.qWait(30)
        self.assertFalse(self.state.property("available"))
        self.assertIn("아직 찾지 못했습니다", self.button("captureRecheckStatus").property("text"))
        self.assertTrue(self.button("captureRecheck").isEnabled())
        self.click("captureRecheck")
        self.assertEqual(worker.property("starts"), 2)
        call(worker, "complete", '{"ok":true,"value":{"capture":true}}', 0, 0)
        QTest.qWait(30)
        self.assertTrue(self.state.property("available"))
        self.assertFalse(self.button("captureRecheck").isVisible())
        self.assertTrue(self.button("captureStart").isEnabled())

    def test_recheck_also_asks_the_shell_to_reprobe_when_offered(self):
        component = QQmlComponent(self.engine)
        component.setData(b"import QtQml\nQtObject { property int probes: 0; function refreshCapabilities() { probes++; } }", QUrl())
        owner = component.create()
        self.components.append(component)
        self.objects.append(owner)
        self.panel.setProperty("stateModel", owner)
        self.state.setProperty("available", False)
        self.assertTrue(call(self.panel, "recheck"))
        self.assertEqual(owner.property("probes"), 1)
        call(self.recheck_worker(), "complete", '{"ok":false,"error":"internal"}', 1, 0)
        QTest.qWait(30)
        self.assertFalse(self.state.property("available"))
        self.assertIn("확인하지 못했습니다", self.button("captureRecheckStatus").property("text"))

    def test_reopened_panel_is_hidden_again_before_delayed_capture(self):
        self.state.hideRequested.connect(lambda: self.panel.setVisible(False))
        call(self.state, "start", "window", 5, False)
        self.assertFalse(self.panel.isVisible())
        self.panel.setVisible(True)  # User returns to the panel during countdown.
        self.timer("captureCountdown")
        self.assertFalse(self.panel.isVisible())
        self.assertEqual(self.hide_count, 2)
        self.assertEqual(self.state.property("phase"), "settling")
        self.assertEqual(self.worker.property("starts"), 0)
        self.timer("captureSettle")
        self.assertEqual(self.worker.property("starts"), 1)
        self.complete()

    def set_clock(self, expression):
        component = QQmlComponent(self.engine)
        component.setData(("import QtQml\nQtObject { property var date: " + expression + " }").encode(), QUrl())
        clock = component.create()
        self.components.append(component)
        self.objects.append(clock)
        self.panel.setProperty("clock", clock)
        return clock

    def two_captures(self):
        self.start_capture()
        self.complete()
        file = "marshmallow-20261202-123900-new.png"
        newer = {**IMAGE, "file": file, "path": IMAGE["folder"] + "/" + file}
        self.start_capture()
        self.complete(newer)
        return newer

    def test_empty_history_explains_itself_until_the_first_capture(self):
        QTest.qWait(30)
        self.assertTrue(self.button("captureHistoryEmpty").isVisible())
        self.assertFalse(self.button("captureHistoryToggle").isVisible())
        self.start_capture()
        self.complete()
        QTest.qWait(30)
        self.assertFalse(self.button("captureHistoryEmpty").isVisible())
        self.click("captureHistoryToggle")
        self.click("captureClearHistory")
        QTest.qWait(30)
        self.assertTrue(self.button("captureHistoryEmpty").isVisible())

    def test_undo_last_capture_from_empty_history_and_dismiss(self):
        self.start_capture()
        self.complete()
        QTest.qWait(30)
        self.click("captureHistoryToggle")
        self.click("captureForgetSelected")
        self.assertTrue(self.button("captureHistoryEmpty").isVisible())
        self.assertTrue(self.button("captureUndoForget").isVisible())
        self.assertGreaterEqual(self.button("captureUndoForget").height(), 48)
        self.click("captureUndoForget")
        self.assertEqual(self.panel.property("selectedPath"), IMAGE["path"])
        self.assertEqual(self.button("captureSelectedName").property("text"), IMAGE["file"])
        self.assertFalse(self.button("captureUndoForget").isVisible())
        self.assertTrue(self.panel.property("historyExpanded"))
        self.click("captureForgetSelected")
        self.click("captureDismissUndo")
        self.assertFalse(self.button("captureUndoForget").isVisible())
        self.assertEqual(variant(self.state.property("recentCaptures")), [])
        self.assertEqual(self.worker.property("starts"), 1)
        self.assertEqual(self.opener.property("starts"), 0)

    def test_history_shows_relative_time_from_the_shared_clock(self):
        clock = self.set_clock("new Date(2026, 11, 2, 12, 40, 0)")
        self.two_captures()
        self.click("captureHistoryToggle")
        self.assertTrue(self.button("captureHistory_0").property("text").startswith("1. 1분 전 · "))
        self.assertTrue(self.button("captureHistory_1").property("text").startswith("2. 5분 전 · 20261202-123456"))
        self.assertIn("5분 전 캡처", self.button("captureHistory_1").property("label"))
        self.assertEqual(self.button("captureSelectedTime").property("text"), "1분 전 촬영")
        # The binding follows the clock; no timer of its own.
        engine = QQmlEngine.contextForObject(clock).engine()
        clock.setProperty("date", engine.evaluate("new Date(2026, 11, 2, 14, 40, 0)"))
        QTest.qWait(5)
        self.assertTrue(self.button("captureHistory_1").property("text").startswith("2. 2시간 전 · "))
        self.panel.setProperty("clock", None)
        QTest.qWait(5)
        self.assertEqual(self.button("captureSelectedTime").property("text"), "12월 2일 12:39 촬영")

    def test_history_keyboard_moves_selection_and_enter_opens(self):
        newer = self.two_captures()
        self.click("captureHistoryToggle")
        first = self.button("captureHistory_0")
        first.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Up)  # Already at the top: stays.
        self.assertEqual(self.window.activeFocusItem().objectName(), "captureHistory_0")
        QTest.keyClick(self.window, Qt.Key_Down)
        QTest.qWait(5)
        self.assertEqual(self.window.activeFocusItem().objectName(), "captureHistory_1")
        self.assertEqual(self.panel.property("selectedPath"), IMAGE["path"])
        QTest.keyClick(self.window, Qt.Key_Down)  # Bottom: stays.
        self.assertEqual(self.window.activeFocusItem().objectName(), "captureHistory_1")
        QTest.keyClick(self.window, Qt.Key_Return)
        self.assertEqual(variant(self.opener.property("command"))[-3:], ["open-path", "file", IMAGE["path"]])
        self.assertTrue(self.state.property("opening"))
        call(self.opener, "complete", '{"ok":true}', 0, 0)
        QTest.qWait(10)
        QTest.keyClick(self.window, Qt.Key_Up)
        QTest.keyClick(self.window, Qt.Key_Enter, Qt.KeypadModifier)
        self.assertEqual(variant(self.opener.property("command"))[-1], newer["path"])
        call(self.opener, "complete", '{"ok":true}', 0, 0)
        QTest.qWait(10)
        self.assertEqual(self.opener.property("starts"), 2)

    def test_history_update_preserves_focused_capture_and_selection(self):
        self.two_captures()
        self.click("captureHistoryToggle")
        self.click("captureHistory_1")
        old = self.button("captureHistory_1")
        old.forceActiveFocus(Qt.TabFocusReason)
        file = "marshmallow-20261202-124000-third.png"
        newest = {**IMAGE, "file": file, "path": IMAGE["folder"] + "/" + file}
        # Simulate the shared state reporting a result from another output.
        call(self.state, "presentResult", {"ok": True, "value": newest})
        QTest.qWait(30)
        self.assertEqual(self.button("captureHistory_2"), old)
        self.assertEqual(self.window.activeFocusItem(), old)
        self.assertEqual(self.panel.property("selectedPath"), IMAGE["path"])
        self.assertTrue(self.button("captureLatest").isVisible())
        QTest.keyClick(self.window, Qt.Key_Up)
        QTest.qWait(10)
        self.assertEqual(self.window.activeFocusItem().objectName(), "captureHistory_1")
        self.click("captureLatest")
        self.assertEqual(self.panel.property("selectedPath"), "")
        self.assertEqual(self.button("captureSelectedName").property("text"), file)

    def test_expired_capture_never_retargets_and_can_recover_when_collapsed(self):
        self.two_captures()
        self.click("captureHistoryToggle")
        self.click("captureHistory_1")
        self.button("captureHistory_1").forceActiveFocus(Qt.TabFocusReason)
        for index in range(8):
            file = f"marshmallow-20261202-124000-extra{index}.png"
            newest = {**IMAGE, "file": file, "path": IMAGE["folder"] + "/" + file}
            call(self.state, "presentResult", {"ok": True, "value": newest})
        QTest.qWait(30)
        self.assertEqual(self.window.activeFocusItem().objectName(), "captureHistoryToggle")
        self.assertEqual(self.panel.property("selectedPath"), IMAGE["path"])
        self.assertFalse(self.button("captureResult_image").isEnabled())
        self.assertIn("사라졌습니다", self.button("captureSelectedName").property("text"))
        self.click("captureHistoryToggle")
        self.assertFalse(self.panel.property("historyExpanded"))
        latest = self.button("captureLatest")
        self.assertTrue(latest.isVisible())
        self.assertGreaterEqual(latest.width(), 48)
        self.assertGreaterEqual(latest.height(), 48)
        self.click("captureLatest")
        self.assertEqual(self.panel.property("selectedPath"), "")
        self.assertTrue(self.button("captureResult_image").isEnabled())
        self.assertEqual(self.button("captureSelectedName").property("text"), newest["file"])

    def test_countdown_is_announced_at_milestones(self):
        call(self.state, "start", "full", 17, False)
        QTest.qWait(30)
        notice = self.button("captureCountdownNotice")
        self.assertEqual(notice.property("text"), "17초 뒤 캡처합니다.")
        self.assertTrue(notice.isVisible())
        self.assertFalse(self.button("captureStatus").isVisible(), "the frozen status is not repeated")
        for seconds, expected in ((16, "17초"), (12, "17초"), (10, "10초"), (7, "10초"), (3, "3초")):
            self.state.setProperty("remainingSeconds", seconds)
            self.assertTrue(notice.property("text").startswith(expected), seconds)
        call(self.state, "cancel")
        QTest.qWait(30)
        self.assertEqual(notice.property("text"), "")
        self.assertFalse(notice.isVisible())
        self.assertTrue(self.button("captureStatus").isVisible())

    def test_retry_survives_panel_recreation_but_never_changes_output(self):
        self.state.setProperty("standaloneMode", True)
        self.panel.setProperty("requestingOutput", "DP-1")
        self.assertTrue(call(self.state, "startForOutput", "current", 0, False, "DP-1"))
        self.timer("captureSettle")
        self.complete(raw='{"ok":false,"message":"저장 실패"}', code=1)
        QTest.qWait(30)
        self.assertTrue(self.button("captureRetry").isVisible())
        # Replace the actual panel instance as the shell does after hiding it.
        old = self.panel
        old.setParentItem(None)
        self.panel = self.create("CapturePanel.qml", {"theme": self.theme, "captureState": self.state,
                                                     "requestingOutput": "DP-2"})
        self.panel.setParentItem(self.window.contentItem())
        self.panel.setSize(self.window.size())
        self.scroller = self.panel.findChild(QObject, "captureScroller")
        QTest.qWait(30)
        self.assertFalse(self.button("captureRetry").isVisible())
        self.panel.setProperty("requestingOutput", "DP-1")
        QTest.qWait(30)
        self.assertTrue(self.button("captureRetry").isVisible())
        self.click("captureDelay_3")
        self.assertFalse(self.button("captureRetry").isVisible())
        self.click("captureDelay_0")
        self.assertTrue(self.button("captureRetry").isVisible())
        self.click("captureRetry")
        self.assertEqual(self.state.property("captureOutput"), "DP-1")
        self.assertTrue(self.state.property("busy"))
        call(self.state, "cancel")

    def test_failed_capture_offers_retry_but_cancel_does_not(self):
        QTest.qWait(30)
        self.assertFalse(self.button("captureRetry").isVisible())
        self.start_capture()
        self.complete(raw='{"ok":false,"message":"저장 실패"}', code=1)
        QTest.qWait(30)
        retry = self.button("captureRetry")
        self.assertTrue(retry.isVisible())
        self.assertGreaterEqual(retry.width(), 48)
        self.assertGreaterEqual(retry.height(), 48)
        self.click("captureRetry")
        self.assertEqual(self.worker.property("starts"), 1, "settling before the helper runs")
        self.assertTrue(self.state.property("busy"))
        self.assertFalse(retry.isVisible())
        call(self.state, "cancel")
        QTest.qWait(30)
        self.assertFalse(self.button("captureRetry").isVisible())


class DaemonCapturePanelTests(CapturePanelTests):
    """The panel fixture with the standalone daemon; only its own test runs."""
    DAEMON = "/opt/marshmallow/bin/marshmallow-daemon"

    def test_recheck_asks_the_daemon(self):
        self.state.setProperty("available", False)
        QTest.qWait(30)
        worker = self.recheck_worker()
        self.click("captureRecheck")
        self.assertEqual(variant(worker.property("command")), [self.DAEMON, "--capture", "capture-check"])
        call(worker, "complete", '{"ok":true,"value":{"capture":true}}', 0, 0)
        QTest.qWait(30)
        self.assertTrue(self.state.property("available"))


# unittest skips non-callable attributes: do not rerun the inherited panel tests.
for _name in dir(CapturePanelTests):
    if _name.startswith("test_") and _name not in vars(DaemonCapturePanelTests):
        setattr(DaemonCapturePanelTests, _name, None)


if __name__ == "__main__":
    if "--require-runtime" in sys.argv:
        sys.argv.remove("--require-runtime")
    unittest.main()
