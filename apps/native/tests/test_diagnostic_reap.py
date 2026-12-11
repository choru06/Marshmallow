"""A diagnostic cleanup may not defeat its bounded runtime."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from apps.native import diagnostic


class DiagnosticReapTests(unittest.TestCase):
    def test_stalled_reap_returns_distinct_result_and_closes_pipe(self):
        for status in ('timeout', 'output-limit', 'launch-error'):
            with self.subTest(status=status):
                child = Mock(returncode=None, pid=123)

                def wait(timeout=None):
                    self.assertIsNotNone(timeout, 'unbounded process wait')
                    self.assertLessEqual(timeout, 0.5)
                    raise subprocess.TimeoutExpired('fixture', timeout)

                child.wait.side_effect = wait
                with patch.object(diagnostic.subprocess, 'Popen', return_value=child), \
                     patch.object(diagnostic, '_capture', return_value=status), \
                     patch.object(os, 'killpg') as kill:
                    result = diagnostic.run_command(['fixture'], cwd='/', env={}, timeout=1)
                self.assertEqual(result['status'], 'cleanup-timeout')
                self.assertIsNone(result['returncode'])
                child.stdout.close.assert_called_once_with()
                kill.assert_called_once_with(123, signal.SIGKILL)
                child.wait.assert_called_once()

    def test_reap_timeout_after_exit_observation_is_not_retried(self):
        child = Mock(returncode=None, pid=123)
        read, write = os.pipe()
        try:
            with os.fdopen(read, 'rb') as reader:
                child.stdout = reader
                child.wait.side_effect = subprocess.TimeoutExpired('fixture', 0.25)
                with patch.object(diagnostic.subprocess, 'Popen', return_value=child), \
                     patch.object(os, 'waitid', return_value=object()), \
                     patch.object(os, 'killpg') as kill:
                    result = diagnostic.run_command(['fixture'], cwd='/', env={}, timeout=1)
                self.assertEqual(result['status'], 'cleanup-timeout')
                self.assertTrue(reader.closed)
                child.wait.assert_called_once()
                kill.assert_called_once_with(123, signal.SIGKILL)
        finally:
            os.close(write)

    def test_real_child_timeout_still_reaps_and_reports_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            result = diagnostic.run_command([sys.executable, '-c', 'import time; time.sleep(10)'],
                                            cwd=Path(directory), env=os.environ.copy(), timeout=1)
        self.assertEqual((result['status'], result['returncode']), ('timeout', -signal.SIGKILL))
        self.assertLess(result['elapsed_ms'], 2000)
