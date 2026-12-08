#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Real supervisor sockets, with a synthetic BOOTTIME jump at the read boundary."""
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

SUPERVISOR = Path(__file__).resolve().parents[1] / 'companion-shell/standalone/session_supervisor.py'

WORKER = '''
import importlib.util, sys, time
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('supervisor', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
clock = time.clock_gettime
read = m.read_request
shift = 0
jumped = False
def boottime(which):
    return clock(which) + (shift if which == time.CLOCK_BOOTTIME else 0)
def read_then_suspend(connection, data):
    global shift, jumped
    result = read(connection, data)
    if not jumped:
        shift += 60
        jumped = True
    return result
child = "import os,sys,time; from pathlib import Path; p=Path(sys.argv[1]); p.with_suffix('.tmp').write_text(os.environ['MARSHMALLOW_SESSION_CONTROL']); p.with_suffix('.tmp').replace(p); time.sleep(30)"
with patch.object(m.time, 'clock_gettime', side_effect=boottime), patch.object(m, 'read_request', side_effect=read_then_suspend):
    sys.exit(m.supervise([sys.executable, '-c', child, sys.argv[3]], sys.argv[2]))
'''


class SessionDeadlineTests(unittest.TestCase):
    def exercise(self, payload):
        with tempfile.TemporaryDirectory(prefix='mm-deadline-') as runtime:
            marker = Path(runtime) / 'endpoint'
            proc = subprocess.Popen([sys.executable, '-B', '-c', WORKER, str(SUPERVISOR), runtime, str(marker)], start_new_session=True)
            try:
                deadline = time.monotonic() + 5
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(.01)
                endpoint = marker.read_text()
                def request(message):
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                        client.settimeout(2)
                        client.connect(endpoint)
                        client.sendall(message)
                        return client.recv(32)
                self.assertEqual(request(payload), b'')
                self.assertIsNone(proc.poll())
                self.assertEqual(request(b'probe\n'), b'ready\n')
                self.assertEqual(request(b'logout\n'), b'accepted\n')
                self.assertEqual(proc.wait(timeout=3), 0)
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=3)

    def test_complete_logout_expires_before_dispatch(self):
        self.exercise(b'logout\n')

    def test_partial_logout_expires_after_read(self):
        self.exercise(b'log')

    def test_status_after_expiry_is_not_published(self):
        self.exercise(b'status\n')


if __name__ == '__main__':
    unittest.main()
