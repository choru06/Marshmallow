# SPDX-License-Identifier: MIT
"""Regression tests for full-context Qt crash diagnostic dispatch, without Qt."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import shell_components


class SuiteDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.script = Path(__file__).with_name("qt610_suite_diagnostics.sh")
        self.python = self.root / "fake-python"
        self.python.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit 7\n')
        self.python.chmod(0o700)
        gdb = self.root / "gdb"
        gdb.write_text("#!/bin/sh\nexit 0\n")
        gdb.chmod(0o700)
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ.get('PATH', '')}")
        self.log = self.root / "run.log"

    def dispatch(self, content):
        self.log.write_text(content)
        return subprocess.run(["bash", str(self.script), str(self.log), str(self.python)],
                              env=self.env, capture_output=True, text=True, timeout=5)

    def test_controls_crash_preserves_full_suite_and_reports_failure(self):
        result = self.dispatch("[accessibility]\nTotals: 27 passed\n[controls]\n"
                               "Received signal 11 (SIGSEGV), code 1\n"
                               "ControlCenterActions::test_display_confirmation function time: 439ms\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["-B", "tests/shell_components.py", "--require-runtime",
                         "--suite", "controls", "--native-backtrace", "Full-suite native diagnostic result: 7"])

    def test_wrapper_only_signal_without_qt_crash_banner(self):
        result = self.dispatch("[accessibility]\nFAIL: Qt Quick Test terminated by SIGABRT (exit -6).\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--suite\naccessibility\n--native-backtrace\n", result.stdout)

    def test_normal_failure_or_unknown_section_does_not_dispatch(self):
        for content in ("[controls]\nFAIL! : some test\n",
                        "[controls]\n[unknown]\nReceived signal 11 (SIGSEGV)\n",
                        "Received signal 11 (SIGSEGV)\n"):
            with self.subTest(content=content):
                result = self.dispatch(content)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), "No recognized fatal signal in a compatibility suite.")

    def test_missing_interpreter_does_not_dispatch(self):
        self.python.unlink()
        result = self.dispatch("[controls]\nReceived signal 11 (SIGSEGV)\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "Qt compatibility log or interpreter unavailable.")


class RunnerArgumentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        for suite in ("accessibility", "controls"):
            (root / f"tst_{suite}.qml").touch()
        self.addCleanup(patch.stopall)
        patch.object(shell_components, "QML_TESTS", root).start()
        self.runner = patch.object(shell_components, "runner_command", return_value=["qt"]).start()
        self.run = patch.object(shell_components, "run_suite", return_value=False).start()
        self.which = patch.object(shell_components.shutil, "which", return_value="/fake/gdb").start()

    def invoke(self, *args):
        with patch.object(sys, "argv", ["shell_components.py", *args]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return shell_components.main()

    def test_full_suite_does_not_require_case_or_mask_failure(self):
        self.assertEqual(self.invoke("--suite", "controls", "--native-backtrace"), 1)
        self.run.assert_called_once()
        args = self.run.call_args.args
        self.assertEqual((args[1].stem, args[3], args[4]), ("tst_controls", [], True))

    def test_single_case_mode_still_available(self):
        case = "ControlCenterActions::test_example"
        self.assertEqual(self.invoke("--suite", "controls", "--case", case, "--native-backtrace"), 1)
        self.assertEqual(self.run.call_args.args[3:], ([case], True))

    def test_backtrace_requires_exactly_one_suite_and_gdb(self):
        for args in ((), ("--suite", "controls", "--suite", "accessibility"), ("--suite", "controls", "--suite", "controls")):
            with self.subTest(args=args), self.assertRaises(SystemExit) as error:
                self.invoke(*args, "--native-backtrace")
            self.assertEqual(error.exception.code, 2)
        self.which.return_value = None
        with self.assertRaises(SystemExit) as error:
            self.invoke("--suite", "controls", "--native-backtrace")
        self.assertEqual(error.exception.code, 2)
        self.runner.assert_not_called()
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
