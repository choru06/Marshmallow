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
        now = 100.0

        def empty_poll(timeout):
            nonlocal now
            now += timeout
            return []

        with patch.object(gpu.time, 'clock_gettime', side_effect=lambda _: now), \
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

    def mock_query(self):
        self.now = 100.0
        child = MagicMock()
        child.poll.return_value = 0
        child.wait.return_value = 0

        def boot_clock(clock_id):
            self.assertEqual(clock_id, gpu.time.CLOCK_BOOTTIME)
            return self.now

        self.enterContext(patch.object(gpu.time, 'clock_gettime', side_effect=boot_clock))
        self.enterContext(patch.object(gpu.time, 'monotonic', return_value=100.0))
        spawn = self.enterContext(patch.object(gpu.subprocess, 'Popen', return_value=child))
        selector = self.enterContext(patch.object(gpu.selectors, 'DefaultSelector'))
        select = selector.return_value.__enter__.return_value.select
        select.return_value = [object()]
        read = self.enterContext(patch.object(gpu.os, 'read', side_effect=[b'valid\n', b'']))
        return child, spawn, select, read

    def test_launch_consumes_query_budget(self):
        child, spawn, select, read = self.mock_query()

        def launch(*args, **kwargs):
            self.now += 1.5
            return child

        spawn.side_effect = launch
        self.assertIsNone(gpu._run_smi(()))
        select.assert_not_called()
        read.assert_not_called()
        child.stdout.close.assert_called_once_with()
        self.assertFalse(gpu._smi_gate.locked())

    def test_unavailable_boot_clock_prevents_launch(self):
        _, spawn, _, _ = self.mock_query()
        with patch.object(gpu.time, 'clock_gettime', side_effect=OSError('clock unavailable')):
            self.assertIsNone(gpu._run_smi(()))
        spawn.assert_not_called()
        self.assertFalse(gpu._smi_gate.locked())

    def test_expired_readiness_does_not_start_a_read(self):
        _, _, select, read = self.mock_query()

        def ready(timeout):
            self.now += 1.5
            return [object()]

        select.side_effect = ready
        self.assertIsNone(gpu._run_smi(()))
        read.assert_not_called()

    def test_empty_select_is_sliced_and_checks_elapsed_boot_time(self):
        _, _, select, read = self.mock_query()

        def resume_without_output(timeout):
            self.now += 2
            return []

        select.side_effect = resume_without_output
        self.assertIsNone(gpu._run_smi(()))
        select.assert_called_once_with(0.25)
        read.assert_not_called()

    def test_query_can_succeed_after_empty_select_and_exit_wait_slice(self):
        child, _, select, _ = self.mock_query()
        events = iter(([], [object()], [object()]))

        def select_slice(timeout):
            self.now += timeout
            return next(events)

        select.side_effect = select_slice
        child.wait.side_effect = [subprocess.TimeoutExpired('fixture', 0.25), 0]
        self.assertEqual(gpu._run_smi(()), 'valid\n')
        self.assertEqual(select.call_count, 3)
        self.assertEqual([call.kwargs['timeout'] for call in child.wait.call_args_list], [0.25, 0.25])

    def test_deadline_expiring_during_eof_read_skips_exit_wait(self):
        child, _, _, read = self.mock_query()

        def eof(*args):
            self.now += 1.5
            return b''

        read.side_effect = eof
        self.assertIsNone(gpu._run_smi(()))
        child.wait.assert_not_called()

    def test_successful_exit_at_deadline_is_rejected(self):
        child, _, _, _ = self.mock_query()

        def exit_at_deadline(timeout):
            self.now += 1.5
            return 0

        child.wait.side_effect = exit_at_deadline
        self.assertIsNone(gpu._run_smi(()))
        child.wait.assert_called_once_with(timeout=0.25)

    def test_exit_wait_is_clipped_to_remaining_boot_budget(self):
        child, _, _, read = self.mock_query()

        def eof(*args):
            self.now += 1.375
            return b''

        def wait(timeout):
            self.now += timeout
            raise subprocess.TimeoutExpired('fixture', timeout)

        read.side_effect = eof
        child.wait.side_effect = wait
        self.assertIsNone(gpu._run_smi(()))
        child.wait.assert_called_once_with(timeout=0.125)

    def test_output_expiring_during_cleanup_is_not_delivered(self):
        child, _, _, _ = self.mock_query()

        def close():
            self.now += 1.5

        child.stdout.close.side_effect = close
        self.assertIsNone(gpu._run_smi(()))
        child.wait.assert_called_once()
        self.assertFalse(gpu._smi_gate.locked())
