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
        now = [100.0]

        def empty_poll(timeout):
            now[0] += timeout
            return []

        with patch.object(gpu.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(gpu.subprocess, 'Popen', return_value=child) as spawn, \
                patch.object(gpu.selectors, 'DefaultSelector') as selector:
            selector.return_value.__enter__.return_value.select.side_effect = empty_poll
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

    def test_suspend_after_readiness_never_reads_late_output(self):
        now = [100.0]
        child = MagicMock()
        child.poll.return_value = 0
        def resumed(_):
            now[0] += 2
            return [object()]
        with patch.object(gpu.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(gpu.time, 'monotonic', return_value=100.0), \
                patch.object(gpu.subprocess, 'Popen', return_value=child), \
                patch.object(gpu.selectors, 'DefaultSelector') as selector, \
                patch.object(gpu.os, 'read', return_value=b'') as read:
            selector.return_value.__enter__.return_value.select.side_effect = resumed
            child.wait.return_value = 0
            self.assertIsNone(gpu._run_smi(()))
            read.assert_not_called()
        child.stdout.close.assert_called_once_with()

    def test_no_input_rechecks_elapsed_time_after_short_wait(self):
        now = [100.0]
        child = MagicMock()
        child.poll.return_value = 0
        waits = []
        def resumed(timeout):
            waits.append(timeout)
            now[0] += 2
            return []
        with patch.object(gpu.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(gpu.time, 'monotonic', return_value=100.0), \
                patch.object(gpu.subprocess, 'Popen', return_value=child), \
                patch.object(gpu.selectors, 'DefaultSelector') as selector:
            selector.return_value.__enter__.return_value.select.side_effect = resumed
            self.assertIsNone(gpu._run_smi(()))
        self.assertEqual(len(waits), 1)
        self.assertLessEqual(waits[0], .25)

    def test_valid_output_after_empty_poll_is_not_lost(self):
        now = [100.0]
        child = MagicMock()
        child.poll.return_value = 0
        child.wait.return_value = 0
        ready = iter(([], [object()], [object()]))
        def select(timeout):
            now[0] += .1
            return next(ready)
        with patch.object(gpu.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(gpu.time, 'monotonic', side_effect=lambda: now[0]), \
                patch.object(gpu.subprocess, 'Popen', return_value=child), \
                patch.object(gpu.selectors, 'DefaultSelector') as selector, \
                patch.object(gpu.os, 'read', side_effect=[b'valid\n', b'']):
            selector.return_value.__enter__.return_value.select.side_effect = select
            self.assertEqual(gpu._run_smi(()), 'valid\n')

    def test_suspend_during_wait_rejects_success(self):
        now = [100.0]
        child = MagicMock()
        child.poll.return_value = 0
        def wait(timeout):
            now[0] += 2
            return 0
        child.wait.side_effect = wait
        with patch.object(gpu.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(gpu.time, 'monotonic', return_value=100.0), \
                patch.object(gpu.subprocess, 'Popen', return_value=child), \
                patch.object(gpu.selectors, 'DefaultSelector') as selector, \
                patch.object(gpu.os, 'read', side_effect=[b'valid\n', b'']):
            selector.return_value.__enter__.return_value.select.return_value = [object()]
            self.assertIsNone(gpu._run_smi(()))
        self.assertLessEqual(child.wait.call_args.kwargs['timeout'], .25)

    def test_malformed_duplicate_device_is_ambiguous_in_either_order(self):
        valid = '0000:01:00.0, 42, 1, 2'
        other = '0000:02:00.0, 12, 1, 2'
        for malformed in ('00000000:01:00.0, 5', '00000000:01:00.0, 5, 1, 2, extra'):
            for rows in ((valid, malformed, other), (malformed, valid, other)):
                with self.subTest(rows=rows):
                    self.assertEqual(gpu.parse_nvidia('\n'.join(rows)),
                                     {'0000:02:00.0': (12, 1048576, 2097152)})
