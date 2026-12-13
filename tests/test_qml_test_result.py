# SPDX-License-Identifier: MIT
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import shell_components
from qml_test_result import crash_target, inspect_result, tolerated_warning, valid_case, segfault_suites


class QuickTestResultTests(unittest.TestCase):
    CASE = "ControlCenterActions::test_bluetooth_battery_is_optional_and_does_not_change_actions"
    PASS = "PASS   : Marshmallow::" + CASE + "()\n"
    TOTALS = "Totals: 3 passed, 0 failed, 0 skipped, 0 blacklisted, 2ms\n"

    def test_normal_and_targeted_pass(self):
        self.assertEqual(inspect_result(0, self.PASS + self.TOTALS), [])
        self.assertEqual(inspect_result(0, self.PASS + self.TOTALS, [self.CASE]), [])
        self.assertEqual(inspect_result(0, self.PASS.replace("()", "(row 1)") + self.TOTALS, [self.CASE]), [])

    def test_crash_is_not_a_missing_suite(self):
        failures = inspect_result(-11, self.PASS + "Received signal 11 (SIGSEGV)\n")
        self.assertTrue(any("SIGSEGV" in failure for failure in failures))
        self.assertTrue(any("interrupted" in failure for failure in failures))
        self.assertFalse(any("did not execute" in failure for failure in failures))

    def test_crash_with_totals_cannot_pass(self):
        self.assertTrue(inspect_result(-11, self.PASS + self.TOTALS, [self.CASE]))
        self.assertTrue(inspect_result(1, self.PASS + self.TOTALS, [self.CASE]))
        self.assertTrue(inspect_result(0, self.PASS.replace("PASS", "FAIL!") + self.TOTALS))

    def test_missing_or_skipped_case_cannot_pass(self):
        for output in (self.TOTALS, self.PASS.replace("PASS", "SKIP") + self.TOTALS,
                       self.PASS.replace(self.CASE, self.CASE + "_other") + self.TOTALS):
            self.assertIn(f"Requested test did not report PASS: {self.CASE}",
                          inspect_result(0, output, [self.CASE]))

    def test_warnings_and_empty_output_still_fail(self):
        for prefix in ("QWARN :", "file:", "qrc:"):
            self.assertTrue(inspect_result(0, self.PASS + prefix + " warning\n" + self.TOTALS))
        self.assertTrue(inspect_result(0, ""))

    TIMER = "QUnifiedTimer::stopAnimationDriver: driver is not running"

    def qwarn(self, message, function="Marshmallow::" + CASE + "()"):
        return f"QWARN  : {function} {message}\n"

    def test_known_qt_animation_timer_warning_is_tolerated(self):
        for function in ("Marshmallow::" + self.CASE + "()",
                         "Marshmallow::" + self.CASE + "(row 1)",
                         "Marshmallow::LauncherTouch::initTestCase()"):
            with self.subTest(function=function):
                output = self.PASS + self.qwarn(self.TIMER, function) + self.TOTALS
                self.assertEqual(inspect_result(0, output), [])
                self.assertEqual(inspect_result(0, output, [self.CASE]), [])
                self.assertTrue(tolerated_warning(self.qwarn(self.TIMER, function).rstrip("\n")))

    def test_near_misses_of_the_tolerated_warning_still_fail(self):
        for line in (self.qwarn(self.TIMER + "."),
                     self.qwarn(self.TIMER + " (extra)"),
                     self.qwarn(self.TIMER.replace("not running", "already running")),
                     self.qwarn("QUnifiedTimer::startAnimationDriver: driver is already running..."),
                     self.qwarn("QUnifiedTimer::stopAnimationDriver: driver is not"),
                     self.qwarn("prefix " + self.TIMER),
                     self.qwarn(self.TIMER.lower()),
                     self.qwarn(self.TIMER, "Marshmallow::" + self.CASE),
                     "QWARN : Marshmallow::" + self.CASE + "() " + self.TIMER + "\n",
                     "QWARN  : " + self.TIMER + "\n",
                     "file:///shell/Foo.qml:1: " + self.TIMER + "\n",
                     "qrc:/Foo.qml:1: " + self.TIMER + "\n"):
            with self.subTest(line=line):
                self.assertFalse(tolerated_warning(line.rstrip("\n")))
                self.assertIn("QML warnings are regressions even when QtTest reports a pass.",
                              inspect_result(0, self.PASS + line + self.TOTALS))

    def test_tolerated_warning_does_not_hide_another_warning(self):
        for other in (self.qwarn("Binding loop detected for property \"width\""),
                      "file:///shell/Foo.qml:3: TypeError: x is undefined\n",
                      "qrc:/Foo.qml:3: ReferenceError: y is not defined\n"):
            with self.subTest(other=other):
                output = self.PASS + self.qwarn(self.TIMER) + other + self.qwarn(self.TIMER) + self.TOTALS
                self.assertIn("QML warnings are regressions even when QtTest reports a pass.",
                              inspect_result(0, output))

    def test_tolerated_warning_does_not_hide_other_failures(self):
        warning = self.qwarn(self.TIMER)
        self.assertTrue(inspect_result(0, self.PASS.replace("PASS", "FAIL!") + warning + self.TOTALS))
        self.assertTrue(inspect_result(-11, self.PASS + warning))
        self.assertTrue(inspect_result(0, warning))

    def test_selector_rejects_options_and_non_test_functions(self):
        self.assertTrue(valid_case(self.CASE))
        for case in ("--help", "test_case", "Test::initTestCase", "Test::test_a; echo hi", "A::test_a\nB::test_b"):
            self.assertFalse(valid_case(case))


    def test_crash_target_uses_actual_failing_case_not_last_pass(self):
        for name in ("test_custom_timer_seconds_and_invalid_input",
                     "test_display_confirmation_keyboard_defaults_to_revert_and_restores_focus",
                     "test_bluetooth_battery_is_optional_and_does_not_change_actions"):
            case = "ControlCenterActions::" + name
            output = ("[accessibility]\n" + self.TOTALS + "[controls]\n" + self.PASS
                      + "Received signal 11 (SIGSEGV), code 1, at instruction address 0x1234\n"
                      + "         " + case + " function time: 170ms, total time: 6214ms\n"
                      + "FAIL: Qt Quick Test terminated by SIGSEGV (exit -11).\n")
            self.assertEqual(crash_target(output), ("controls", case))

    def test_accessibility_crash_target(self):
        case = "ShellAccessibility::test_keyboard"
        self.assertEqual(crash_target("[accessibility]\nReceived signal 6 (SIGABRT)\n"
                                     + case + " function time: 1ms, total time: 2ms\n"),
                         ("accessibility", case))

    def test_crash_target_requires_signal_and_matching_suite(self):
        timing = self.CASE + " function time: 1ms, total time: 2ms\n"
        fatal = "Received signal 11 (SIGSEGV)\n"
        for output in ("[controls]\n" + self.PASS + self.TOTALS,
                       "[controls]\n" + timing,
                       "[controls]\n" + fatal,
                       "[accessibility]\n" + fatal + timing,
                       "[controls]\n" + fatal + "[other]\n" + timing,
                       "[controls]\n" + fatal + timing.replace("test_", "init_"),
                       "[controls]\n" + fatal + timing.replace(" function", ";echo function")):
            with self.subTest(output=output):
                self.assertIsNone(crash_target(output))


class NativeCrashDiagnosticsTests(unittest.TestCase):
    FAILURE = "FAIL: Qt Quick Test terminated by SIGSEGV (exit -11)."

    def test_select_crashed_suite_not_a_hardcoded_case(self):
        for case in ("test_custom_timer_seconds_and_invalid_input",
                     "test_display_confirmation_keyboard_defaults_to_revert_and_restores_focus",
                     "test_bluetooth_battery_is_optional_and_does_not_change_actions"):
            with self.subTest(case=case):
                output = ("[accessibility]\nTotals: 27 passed, 0 failed\n[controls]\n"
                          "Received signal 11 (SIGSEGV)\n"
                          f" ControlCenterActions::{case} function time: 12ms\n{self.FAILURE}\n")
                self.assertEqual(segfault_suites(output, ("accessibility", "controls")), ["controls"])

    def test_only_allowed_crashed_suites_and_no_duplicates(self):
        output = (f"{self.FAILURE}\n[unknown]\n{self.FAILURE}\n"
                  f"[controls]\n{self.FAILURE}\n{self.FAILURE}\n"
                  f"[accessibility]\n{self.FAILURE}\n")
        self.assertEqual(segfault_suites(output, ("accessibility", "controls")),
                         ["controls", "accessibility"])
        self.assertEqual(segfault_suites("[controls]\nFAIL: ordinary assertion\n", ("controls",)), [])

    def test_full_suite_backtrace_retains_failure_status(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            suite = root / "tst_controls.qml"
            suite.touch()
            with patch.object(shell_components, "QML_TESTS", root), \
                 patch.object(shell_components, "runner_command", return_value=["qt-runner"]), \
                 patch.object(shell_components.shutil, "which", return_value="/usr/bin/gdb"), \
                 patch.object(shell_components, "run_suite", return_value=False) as run, \
                 patch.object(sys, "argv", ["shell_components.py", "--suite", "controls", "--native-backtrace"]), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(shell_components.main(), 1)
                run.assert_called_once()
                self.assertEqual(run.call_args.args[1], suite)
                self.assertEqual(run.call_args.args[3:], ([], True))

    def test_backtrace_requires_one_explicit_suite_and_gdb(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "tst_controls.qml").touch()
            (root / "tst_accessibility.qml").touch()
            for args, gdb in (([], "/usr/bin/gdb"),
                              (["--suite", "controls", "--suite", "accessibility"], "/usr/bin/gdb"),
                              (["--suite", "controls"], None)):
                with self.subTest(args=args, gdb=gdb), \
                     patch.object(shell_components, "QML_TESTS", root), \
                     patch.object(shell_components.shutil, "which", return_value=gdb), \
                     patch.object(sys, "argv", ["shell_components.py", "--native-backtrace", *args]), \
                     contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                    shell_components.main()
                self.assertEqual(error.exception.code, 2)

    def test_parallel_suites_report_in_suite_order_and_keep_failures(self):
        import threading
        import time
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            names = ("alpha", "beta", "gamma", "delta")
            for name in names:
                (root / f"tst_{name}.qml").touch()
            active = []
            peak = []
            lock = threading.Lock()

            def fake_run(command, suite, env, cases, native_backtrace, emit=print):
                name = suite.stem[4:]
                with lock:
                    active.append(name)
                    peak.append(len(active))
                # The first suite finishes last; its report must still come first.
                time.sleep(0.15 if name == "alpha" else 0.02)
                with lock:
                    active.remove(name)
                emit(f"[{name}]")
                return name != "gamma"

            output = io.StringIO()
            with patch.object(shell_components, "QML_TESTS", root), \
                 patch.object(shell_components, "runner_command", return_value=["qt-runner"]), \
                 patch.object(shell_components, "run_suite", side_effect=fake_run), \
                 patch.object(sys, "argv", ["shell_components.py", "--jobs", "4"]), \
                 contextlib.redirect_stdout(output):
                self.assertEqual(shell_components.main(), 1)
            headings = [line for line in output.getvalue().splitlines() if line.startswith("[")]
            self.assertEqual(headings, [f"[{name}]" for name in sorted(names)])
            self.assertGreater(max(peak), 1)
            self.assertIn("Suites: 3 passed, 1 failed, 4 discovered", output.getvalue())

    def test_tolerated_warning_stays_in_the_log_and_is_counted(self):
        warning = ("QWARN  : Marshmallow::QtAnimationTimerRace::test_cancelled_pending_timer() "
                   "QUnifiedTimer::stopAnimationDriver: driver is not running")
        qt_output = (f"PASS   : Marshmallow::QtAnimationTimerRace::initTestCase()\n{warning}\n"
                     "PASS   : Marshmallow::QtAnimationTimerRace::test_cancelled_pending_timer()\n"
                     f"{warning}\nTotals: 3 passed, 0 failed, 0 skipped, 0 blacklisted, 9ms\n")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("alpha", "beta"):
                (root / f"tst_{name}.qml").write_text("import QtQuick\n")
            completed = subprocess.CompletedProcess([], 0, stdout=qt_output)
            output = io.StringIO()
            with patch.object(shell_components, "QML_TESTS", root), \
                 patch.object(shell_components, "runner_command", return_value=["qt-runner"]), \
                 patch.object(shell_components, "prepare_component",
                              side_effect=lambda suite, work: (suite, root)), \
                 patch.object(shell_components.subprocess, "run", return_value=completed), \
                 patch.object(sys, "argv", ["shell_components.py", "--jobs", "1"]), \
                 contextlib.redirect_stdout(output):
                self.assertEqual(shell_components.main(), 0)
        text = output.getvalue()
        self.assertEqual(text.count(warning), 4)
        self.assertIn("Suites: 2 passed, 0 failed, 2 discovered", text)
        self.assertIn("Tolerated Qt warnings: 4 (QUnifiedTimer::stopAnimationDriver: driver is not running)", text)

    def test_crash_log_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "qt.log"
            log.write_text(f"[controls]\n{self.FAILURE}\n")
            result = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("qml_test_result.py")),
                                     str(log), "accessibility", "controls"],
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout, "controls\n")


if __name__ == "__main__":
    unittest.main()
