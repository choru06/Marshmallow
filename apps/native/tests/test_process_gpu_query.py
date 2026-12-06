"""The optional NVIDIA helper must never wait forever for a stuck driver."""
import stat
import subprocess
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

from apps.native import process_gpu as gpu


class NvidiaQueryTests(unittest.TestCase):
    def setUp(self):
        binary = MagicMock()
        binary.stat.return_value = Mock(st_uid=0, st_mode=stat.S_IFREG | 0o755)
        binary.__str__.return_value = sys.executable
        self.enterContext(patch.object(gpu, 'SMI', binary))

    def test_stalled_child_never_blocks_or_starts_another_query(self):
        child = MagicMock()
        child.__enter__.return_value = child
        child.__exit__.side_effect = lambda *args: child.wait()
        child.poll.return_value = None

        def wait(timeout=None):
            self.assertIsNotNone(timeout, 'cleanup must not wait indefinitely')
            self.assertLessEqual(timeout, 0.2)
            raise subprocess.TimeoutExpired('fixture', timeout)

        child.wait.side_effect = wait
        with patch.object(gpu.subprocess, 'Popen', return_value=child) as spawn, \
                patch.object(gpu.selectors, 'DefaultSelector') as selector:
            selector.return_value.__enter__.return_value.select.return_value = []
            self.assertIsNone(gpu._run_smi(()))
            child.kill.assert_called_once_with()
            child.stdout.close.assert_called_once_with()
            self.assertIsNone(gpu._run_smi(()))
            spawn.assert_called_once()
            # A later exit releases the guard, not a retry of the old command.
            child.poll.return_value = -9
            self.assertIsNone(gpu._run_smi(()))
            self.assertEqual(spawn.call_count, 2)
            child.kill.assert_called_once_with()

    def test_concurrent_query_returns_unavailable_without_spawning(self):
        with gpu._smi_gate, patch.object(gpu.subprocess, 'Popen') as spawn:
            self.assertIsNone(gpu._run_smi(()))
            spawn.assert_not_called()

    def test_real_child_output_and_bounded_failures(self):
        self.assertEqual(gpu._run_smi(('-c', 'print("fixture")')), 'fixture\n')
        for code in ('raise SystemExit(1)', 'import sys; sys.stdout.buffer.write(b"\\xff")',
                     'print("x" * 9000)', 'import time; time.sleep(10)'):
            with self.subTest(code=code):
                self.assertIsNone(gpu._run_smi(('-c', code)))
        self.assertEqual(gpu._run_smi(('-c', 'print("recovered")')), 'recovered\n')
