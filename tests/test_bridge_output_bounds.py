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

if __name__ == '__main__':
    unittest.main()
