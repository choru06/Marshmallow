"""A failure to admit one control peer must not terminate the compositor."""
import errno
import os
import selectors
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell/standalone'))
import session_supervisor as supervisor


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Path(temp.name)

    def client(self, exercise):
        result = []
        def worker():
            try:
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    endpoints = list(self.runtime.glob('mm-session-*/control'))
                    if endpoints:
                        try:
                            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                                peer.settimeout(4)
                                peer.connect(str(endpoints[0]))
                                result.append(exercise(peer, endpoints[0]))
                                return
                        except (FileNotFoundError, ConnectionRefusedError):
                            pass
                    time.sleep(.005)
                result.append(TimeoutError('control socket unavailable'))
            except Exception as error:
                result.append(error)
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        return thread, result

    def supervise(self, seconds=0.65):
        return supervisor.supervise([sys.executable, '-c',
            f'import time; time.sleep({seconds}); raise SystemExit(23)'], self.runtime)

    def test_transient_accept_errors_recover_without_terminating_child(self):
        real_accept = socket.socket.accept
        failures = [errno.ECONNABORTED, errno.EMFILE, errno.ENOMEM]
        attempts = []
        def accept(server):
            attempts.append(time.monotonic())
            if failures:
                code = failures.pop(0)
                raise OSError(code, os.strerror(code))
            return real_accept(server)
        def probe(peer, _endpoint):
            peer.sendall(b'probe\n')
            return peer.recv(32)
        thread, result = self.client(probe)
        with patch.object(socket.socket, 'accept', accept):
            self.assertEqual(self.supervise(), 23)
        thread.join(5)
        self.assertEqual(result, [b'ready\n'])
        self.assertGreaterEqual(len(attempts), 4)
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_persistent_fd_exhaustion_is_not_a_busy_loop_and_child_exit_wakes(self):
        attempts = []
        def accept(_server):
            attempts.append(time.monotonic())
            raise OSError(errno.EMFILE, 'fixture descriptor exhaustion')
        def wait(peer, _endpoint):
            peer.sendall(b'probe\n')
            try:
                return peer.recv(32)
            except (ConnectionResetError, BrokenPipeError):
                return b''
        thread, result = self.client(wait)
        with patch.object(socket.socket, 'accept', accept):
            self.assertEqual(self.supervise(.45), 23)
        thread.join(5)
        self.assertEqual(result, [b''])
        self.assertGreaterEqual(len(attempts), 2)
        self.assertTrue(all(b - a >= .05 for a, b in zip(attempts, attempts[1:])), attempts)
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_recovery_never_replays_backlogged_logout(self):
        real_accept = socket.socket.accept
        remaining = [errno.EMFILE] * 4
        drained = threading.Event()

        def accept(server):
            if remaining:
                code = remaining.pop()
                raise OSError(code, os.strerror(code))
            try:
                return real_accept(server)
            except BlockingIOError:
                drained.set()
                raise

        def requests(peer, endpoint):
            peer.sendall(b'logout\n')
            stale = peer.recv(32)
            if stale != b'denied\n':
                return stale, None, None
            if not drained.wait(2):
                raise TimeoutError('recovery backlog was not drained')

            def request(command):
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as fresh:
                    fresh.settimeout(4)
                    fresh.connect(str(endpoint))
                    fresh.sendall(command)
                    return fresh.recv(32)
            return stale, request(b'probe\n'), request(b'logout\n')

        thread, result = self.client(requests)
        with patch.object(socket.socket, 'accept', accept):
            self.assertEqual(self.supervise(5), 0)
        thread.join(5)
        self.assertEqual(result, [(b'denied\n', b'ready\n', b'accepted\n')])
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_clock_failure_during_admission_does_not_leave_stale_selector_key(self):
        real_clock = supervisor.request_clock
        calls = []
        stale = []

        class ObservedSelector(selectors.DefaultSelector):
            def select(self, timeout=None):
                stale.extend(key.fd for key in self.get_map().values()
                             if isinstance(key.fileobj, socket.socket) and key.fileobj.fileno() < 0)
                return super().select(timeout)
        def clock():
            calls.append(True)
            if len(calls) == 1:
                raise OSError('fixture clock failure')
            return real_clock()
        def probe_twice(peer, endpoint):
            peer.sendall(b'probe\n')
            try:
                first = peer.recv(32)
            except ConnectionResetError:
                first = b''
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as next_peer:
                next_peer.settimeout(4)
                next_peer.connect(str(endpoint))
                next_peer.sendall(b'probe\n')
                return first, next_peer.recv(32)
        thread, result = self.client(probe_twice)
        with patch.object(supervisor, 'request_clock', clock), \
                patch.object(selectors, 'DefaultSelector', ObservedSelector):
            self.assertEqual(self.supervise(), 23)
        thread.join(5)
        self.assertEqual(result, [(b'', b'ready\n')])
        self.assertEqual(stale, [], 'closed peer must not remain registered')
        self.assertEqual(list(self.runtime.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
