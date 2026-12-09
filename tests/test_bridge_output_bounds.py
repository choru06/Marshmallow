# SPDX-License-Identifier: MIT
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location('bridge', Path(__file__).resolve().parents[1] / 'companion-shell/bridge.py')
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class BoundedOutputTests(unittest.TestCase):
    def command(self, source):
        return [sys.executable, '-c', source]

    def test_overflow_on_each_pipe_and_combined(self):
        for source in ('import os; os.write(1, b"x"*65537)',
                       'import os; os.write(2, b"x"*65537)',
                       'import os; os.write(1, b"x"*32768); os.write(2, b"y"*32769)'):
            with self.subTest(source=source), patch.object(bridge, 'COMMAND_OUTPUT_LIMIT', 65536, create=True):
                with self.assertRaisesRegex(subprocess.SubprocessError, 'output limit'):
                    bridge.output(self.command(source))

    def test_exact_limit_and_both_pipes_drain(self):
        with patch.object(bridge, 'COMMAND_OUTPUT_LIMIT', 262144, create=True):
            result = bridge.output(self.command('import os; os.write(2, b"e"*131072); os.write(1, b"a"*131072)'))
        self.assertEqual(result, 'a'*131072)

    def test_locale_utf8_and_newlines(self):
        with patch.dict(os.environ, {'LC_ALL': 'ko_KR.UTF-8'}):
            result = bridge.output(self.command('import os; os.write(1, os.environ["LC_ALL"].encode()+b"\\r\\n"+"한글".encode()+b"\\xff\\r")'))
            self.assertEqual(os.environ['LC_ALL'], 'ko_KR.UTF-8')
        self.assertEqual(result, 'C\n한글\ufffd\n')

    def test_nonzero_keeps_status_and_text(self):
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            bridge.output(self.command('import sys; print("out"); print("err", file=sys.stderr); sys.exit(7)'))
        self.assertEqual((raised.exception.returncode, raised.exception.stdout, raised.exception.stderr), (7, 'out\n', 'err\n'))

    def test_deadline_applies_to_stream_and_after_eof(self):
        for source in ('import os,time; os.write(1,b"x"); time.sleep(3)',
                       'import os,time; os.close(1); os.close(2); time.sleep(3)'):
            start = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                bridge.output(self.command(source), timeout=.15)
            self.assertLess(time.monotonic()-start, 1.5)

    def test_no_fd_leak_or_live_child_after_repeated_overflow(self):
        original = subprocess.Popen
        children = []
        def launch(*args, **kwargs):
            child = original(*args, **kwargs)
            children.append(child)
            return child
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(bridge, 'COMMAND_OUTPUT_LIMIT', 1024, create=True), patch.object(bridge.subprocess, 'Popen', side_effect=launch):
            for _ in range(6):
                with self.assertRaises(subprocess.SubprocessError):
                    bridge.output(self.command('import os,time; os.write(1,b"x"*8192); time.sleep(3)'), timeout=1)
        self.assertTrue(all(child.poll() is not None for child in children))
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)


class DeadlineTests(unittest.TestCase):
    def test_suspend_while_pipes_ready_rejects_reply(self):
        # Advance only the elapsed boot clock, not monotonic (simulated suspend).
        now = [0.0]
        original = bridge.selectors.PollSelector.select
        def select(selector, timeout=None):
            result = original(selector, timeout)
            now[0] += 10
            return result
        with patch.object(bridge, '_command_clock', side_effect=lambda: now[0], create=True), \
             patch.object(bridge.selectors.PollSelector, 'select', select):
            with self.assertRaises(subprocess.TimeoutExpired):
                bridge.output([sys.executable, '-c', 'print("ready")'], timeout=2)

    def test_suspend_after_eof_rejects_success(self):
        now = [0.0]
        original = subprocess.Popen.wait
        def wait(child, timeout=None):
            code = original(child, timeout=timeout)
            now[0] += 10
            return code
        with patch.object(bridge, '_command_clock', side_effect=lambda: now[0], create=True), \
             patch.object(subprocess.Popen, 'wait', wait):
            with self.assertRaises(subprocess.TimeoutExpired):
                bridge.output([sys.executable, '-c', 'print("ready")'], timeout=2)

    def test_stalled_reap_never_uses_context_wait(self):
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = subprocess.TimeoutExpired('child', .2)
        child.__enter__ = Mock(return_value=child)
        child.__exit__ = Mock(side_effect=AssertionError('unbounded context wait'))
        with patch.object(bridge.subprocess, 'Popen', return_value=child), \
             patch.object(bridge, '_command_clock', side_effect=[0., 10., 10.], create=True):
            # Fail registration deliberately; this exercises cleanup without
            # pretending to put a real process into uninterruptible sleep.
            with patch.object(bridge.selectors.PollSelector, 'register', side_effect=OSError('fixture')):
                with self.assertRaisesRegex(OSError, 'fixture'):
                    bridge.output(['fixture'], timeout=1)
        child.kill.assert_called_once_with()
        child.wait.assert_called_once_with(timeout=.2)
        child.stdout.close.assert_called_once_with()
        child.stderr.close.assert_called_once_with()

    def test_real_timeout_and_normal_result(self):
        start = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            bridge.output([sys.executable, '-c', 'import time; time.sleep(3)'], timeout=.1)
        self.assertLess(time.monotonic()-start, 1.0)
        self.assertEqual(bridge.output([sys.executable, '-c', 'print("한글")']), '한글\n')


if __name__ == '__main__':
    unittest.main()
