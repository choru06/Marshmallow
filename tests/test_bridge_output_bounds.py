# SPDX-License-Identifier: MIT
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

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


class StalledChild:
    """Model a child which cannot be reaped yet; do not create real D-state."""
    def __init__(self):
        self.stdout = os.fdopen(os.open('/dev/null', os.O_RDONLY), 'rb')
        self.stderr = os.fdopen(os.open('/dev/null', os.O_RDONLY), 'rb')
        self.reaped = False
        self.waits = []
        self.killed = False

    def poll(self):
        return 0 if self.reaped else None

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if timeout is None:
            raise AssertionError('unbounded wait')
        raise subprocess.TimeoutExpired('fixture', timeout)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stdout.close()
        self.stderr.close()
        self.wait()


class ChildLifetimeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(bridge, '_command_stalled', [], create=True))
        self.enterContext(patch.object(bridge, '_command_active', 0, create=True))

    def test_stalled_child_cleanup_bounded_and_admission_recovers(self):
        children = []
        def launch(*args, **kwargs):
            child = StalledChild()
            children.append(child)
            return child
        with patch.object(bridge,'COMMAND_MAX_CHILDREN',2,create=True), \
             patch.object(bridge.subprocess,'Popen',side_effect=launch):
            for _ in range(2):
                with self.assertRaises(subprocess.TimeoutExpired):
                    bridge.output(['fixture'],timeout=.05)
            self.assertTrue(all(c.stdout.closed and c.stderr.closed and c.killed for c in children))
            self.assertTrue(all(None not in c.waits for c in children))
            with self.assertRaisesRegex(subprocess.SubprocessError,'child limit'):
                bridge.output(['fixture'])
            self.assertEqual(len(children),2)
            children[0].reaped = True
            with self.assertRaises(subprocess.TimeoutExpired):
                bridge.output(['fixture'],timeout=.05)
            self.assertEqual(len(children),3)

    def test_launch_failure_does_not_consume_slot(self):
        with patch.object(bridge,'COMMAND_MAX_CHILDREN',1,create=True), \
             patch.object(bridge.subprocess,'Popen',side_effect=OSError('launch')):
            for _ in range(3):
                with self.assertRaisesRegex(OSError,'launch'):
                    bridge.output(['fixture'])

    def test_real_output_timeout_and_overflow_releases_budget(self):
        before = len(os.listdir('/proc/self/fd'))
        for _ in range(4):
            self.assertEqual(bridge.output([sys.executable,'-c','print("한글")']),'한글\n')
            with self.assertRaises(subprocess.TimeoutExpired):
                bridge.output([sys.executable,'-c','import time;time.sleep(2)'],timeout=.05)
            with patch.object(bridge,'COMMAND_OUTPUT_LIMIT',1024):
                with self.assertRaisesRegex(subprocess.SubprocessError,'output limit'):
                    bridge.output([sys.executable,'-c','import os;os.write(1,b"x"*8192)'])
        self.assertEqual(len(os.listdir('/proc/self/fd')),before)
        self.assertEqual(bridge._command_active,0)
        self.assertEqual(bridge._command_stalled,[])


if __name__ == '__main__':
    unittest.main()
