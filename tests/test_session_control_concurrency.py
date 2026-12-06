#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise real Unix sockets and child lifetimes without a compositor."""
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SUPERVISOR = ROOT / 'companion-shell/standalone/session_supervisor.py'


class ConcurrentControlTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='mm-control-')
        self.addCleanup(folder.cleanup)
        self.runtime = Path(folder.name)
        marker = self.runtime / 'endpoint'
        child = ('import os,sys,time; from pathlib import Path; '
                 'p=Path(sys.argv[1]); p.with_suffix(".tmp").write_text(os.environ["MARSHMALLOW_SESSION_CONTROL"]); '
                 'p.with_suffix(".tmp").replace(p); time.sleep(30)')
        code = ('import importlib.util,sys; '
                's=importlib.util.spec_from_file_location("supervisor",sys.argv[1]); '
                'm=importlib.util.module_from_spec(s); s.loader.exec_module(m); '
                'sys.exit(m.supervise([sys.executable,"-c",sys.argv[3],sys.argv[4]],sys.argv[2]))')
        self.proc = subprocess.Popen([sys.executable, '-B', '-c', code, str(SUPERVISOR),
                                      str(self.runtime), child, str(marker)], start_new_session=True)
        self.addCleanup(self.stop)
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(.01)
        self.endpoint = marker.read_text()

    def stop(self):
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait(timeout=3)

    def connect(self):
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(client.close)
        client.settimeout(1)
        client.connect(self.endpoint)
        return client

    def request(self, message, timeout=1):
        with self.connect() as client:
            client.settimeout(timeout)
            client.sendall(message)
            return client.recv(32)

    def test_partial_peer_does_not_delay_other_status(self):
        with self.connect() as slow:
            slow.sendall(b'pro')
            self.assertEqual(self.request(b'status\n', timeout=.15), b'ready\n')
            slow.sendall(b'be\n')
            self.assertEqual(slow.recv(32), b'ready\n')

    def test_partial_peer_does_not_delay_logout(self):
        with self.connect() as slow:
            slow.sendall(b'log')
            self.assertEqual(self.request(b'logout\n', timeout=.15), b'accepted\n')
            self.assertEqual(self.proc.wait(timeout=3), 0)
            self.assertFalse(Path(self.endpoint).exists())

    def test_unfinished_frames_expire_and_do_not_block_later_requests(self):
        with self.connect() as slow:
            slow.sendall(b'log')
            self.assertEqual(slow.recv(32), b'')
            self.assertEqual(self.request(b'probe\n'), b'ready\n')
            self.assertIsNone(self.proc.poll())

    def test_invalid_frame_never_logs_out(self):
        for message in (b'logout\nprobe\n', b'x'*32, b'unknown\n'):
            self.assertEqual(self.request(message), b'denied\n')
        self.assertEqual(self.request(b'status\n'), b'ready\n')


if __name__ == '__main__':
    unittest.main()
