# SPDX-License-Identifier: MIT
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'compositor_ipc', ROOT / 'companion-shell/standalone/compositor_ipc.py')
ipc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ipc)


class RecoveryTests(unittest.TestCase):
    def query_script(self, script, timeout=2):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / 'compositor-fixture'
            binary.write_text(f'#!{sys.executable}\n' + script, encoding='utf-8')
            binary.chmod(0o700)
            real_popen = subprocess.Popen
            children = []

            def capture(*args, **kwargs):
                child = real_popen(*args, **kwargs)
                children.append(child)
                return child

            before = len(os.listdir('/proc/self/fd'))
            with patch.object(ipc, 'find_compositor_bin', return_value=str(binary)), \
                    patch.object(ipc.subprocess, 'Popen', side_effect=capture):
                reply = ipc.status(timeout=timeout)
            self.assertEqual(len(children), 1)
            self.assertIsNotNone(children[0].poll())
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)
            return reply

    def test_invalid_json_values(self):
        for raw in (b'{"ok":true,"value":NaN}', b'{"ok":true,"value":Infinity}',
                    b'{"ok":true,"value":-Infinity}', b'{"ok":true,"value":1e9999}',
                    b'{"ok":true,"value":"\\ud800"}', b'{"ok":true,"\\udfff":1}',
                    b'{"ok":true,"value":"\xff"}', b'{"ok":false,"ok":true}'):
            with self.subTest(raw=raw):
                reply = self.query_script(f'import os\nos.write(1, {raw!r})\n')
                self.assertFalse(reply['ok'])
                self.assertIn('invalid JSON', reply['error'])

    def test_deep_json_is_rejected(self):
        raw = b'{"ok":true,"nested":' + b'[' * 2000 + b'0' + b']' * 2000 + b'}'
        reply = self.query_script(f'import os\nos.write(1, {raw!r})\n')
        self.assertFalse(reply['ok'])
        self.assertIn('invalid JSON', reply['error'])

    def test_valid_unicode_escaped_delimiters_and_numbers(self):
        label = '"\\' + '[{' * 100 + '😀'
        raw = json.dumps({'ok': True, 'value': label, 'ratio': 1.25}).encode('ascii')
        self.assertEqual(self.query_script(f'import os\nos.write(1, {raw!r})\n'),
                         {'ok': True, 'value': label, 'ratio': 1.25})

    def test_suspend_during_pipe_wait_expires_response(self):
        actual_clock = time.clock_gettime
        actual_select = ipc.selectors.DefaultSelector.select
        offset = 0

        def clock(clock_id):
            return actual_clock(clock_id) + (offset if clock_id == time.CLOCK_BOOTTIME else 0)

        def select(selector, timeout=None):
            nonlocal offset
            events = actual_select(selector, timeout)
            if events:
                offset = 60
            return events

        with patch.object(ipc.time, 'clock_gettime', side_effect=clock), \
                patch.object(ipc.selectors.DefaultSelector, 'select', select):
            reply = self.query_script('import os\nos.write(1, b\'{"ok":true}\')\n')
        self.assertEqual(reply, {'ok': False, 'error': 'timed out after 2s'})

    def test_suspend_after_eof_before_exit_expires_response(self):
        actual_clock = time.clock_gettime
        actual_wait = ipc.subprocess.Popen.wait
        offset = 0

        def clock(clock_id):
            return actual_clock(clock_id) + (offset if clock_id == time.CLOCK_BOOTTIME else 0)

        def wait(process, *args, **kwargs):
            nonlocal offset
            code = actual_wait(process, *args, **kwargs)
            offset = 60
            return code

        with patch.object(ipc.time, 'clock_gettime', side_effect=clock), \
                patch.object(ipc.subprocess.Popen, 'wait', wait):
            reply = self.query_script('import os\nos.write(1, b\'{"ok":true}\')\nos.close(1)\nos.close(2)\n')
        self.assertEqual(reply, {'ok': False, 'error': 'timed out after 2s'})

    def test_unreapable_child_cannot_block_error_recovery(self):
        child = MagicMock()
        child.__enter__.return_value = child
        child.poll.return_value = None
        wait_timeouts = []

        def wait(timeout=None):
            wait_timeouts.append(timeout)
            if timeout is None:
                raise AssertionError('unbounded child wait')
            raise subprocess.TimeoutExpired(['fixture'], timeout)

        child.wait.side_effect = wait
        # Deliberately reject the context-manager path as it implicitly waits.
        # Simulate a kernel-stalled child without leaving a real process behind.
        with patch.object(ipc, 'find_compositor_bin', return_value='/fixture'), \
                patch.object(ipc.subprocess, 'Popen', return_value=child), \
                patch.object(ipc.selectors.DefaultSelector, 'register', side_effect=OSError('selector failed')):
            reply = ipc.status()
        self.assertFalse(reply['ok'])
        self.assertIn('selector failed', reply['error'])
        child.kill.assert_called_once_with()
        child.stdout.close.assert_called_once_with()
        child.stderr.close.assert_called_once_with()
        self.assertEqual(wait_timeouts, [0.25])


if __name__ == '__main__':
    unittest.main()
