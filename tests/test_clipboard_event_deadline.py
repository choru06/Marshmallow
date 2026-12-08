# SPDX-License-Identifier: MIT
"""Real pipe tests for the per-copy clipboard worker, not the host clipboard."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

HELPER = Path(__file__).resolve().parents[1] / 'companion-shell' / 'clipboard_event.py'


class ClipboardEventDeadlineTests(unittest.TestCase):
    def test_stalled_transfer_drops_partial_text_and_exits(self):
        with subprocess.Popen([sys.executable, '-B', str(HELPER)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env={**os.environ, 'CLIPBOARD_STATE': 'data'}) as child:
            try:
                child.stdin.write(b'incomplete private text')
                child.stdin.flush()
                # Leave stdin open, as a stalled producer would.
                self.assertEqual(child.wait(timeout=4), 0)
                self.assertEqual(child.stdout.read(), b'')
                self.assertEqual(child.stderr.read(), b'')
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=2)

    def test_fragmented_utf8_and_exact_limit_are_preserved(self):
        payload = '한글 clipboard\n'.encode()
        with subprocess.Popen([sys.executable, '-B', str(HELPER)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env={**os.environ, 'CLIPBOARD_STATE': 'data'}) as child:
            try:
                child.stdin.write(payload[:2])
                child.stdin.flush()
                time.sleep(.02)
                child.stdin.write(payload[2:])
                child.stdin.close()
                self.assertEqual(child.wait(timeout=4), 0)
                self.assertEqual(json.loads(child.stdout.read()), {'text': payload.decode()})
                self.assertEqual(child.stderr.read(), b'')
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=2)
        for data, expected in [(b'x' * 32768, {'text': 'x' * 32768}),
                               (b'x' * 32769, None), (b'\xff', None), (b'x\0', None), (b' \n', None)]:
            with self.subTest(size=len(data)):
                result = subprocess.run([sys.executable, '-B', str(HELPER)], input=data,
                                        capture_output=True, check=True, timeout=4,
                                        env={**os.environ, 'CLIPBOARD_STATE': 'data'})
                self.assertEqual(json.loads(result.stdout) if result.stdout else None, expected)
                self.assertEqual(result.stderr, b'')

    def test_sensitive_state_does_not_wait_for_input(self):
        with subprocess.Popen([sys.executable, '-B', str(HELPER)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env={**os.environ, 'CLIPBOARD_STATE': 'sensitive'}) as child:
            try:
                self.assertEqual(child.wait(timeout=1), 0)
                self.assertEqual(child.stdout.read(), b'')
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=2)


if __name__ == '__main__':
    unittest.main()
