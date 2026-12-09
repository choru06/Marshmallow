# SPDX-License-Identifier: MIT
"""QMP elapsed send boundary and incremental framing, without a real VM."""
import json
import select
import socket
import threading
import time
import unittest
from unittest.mock import patch

from apps.compat import qmp as m


class CountingBuffer(bytearray):
    searched = 0

    def find(self, needle, start=0):
        self.searched += len(self) - start
        return super().find(needle, start)


class Fragmented:
    def __init__(self, data, chunk=64):
        self.data, self.chunk, self.offset = data, chunk, 0

    def settimeout(self, timeout):
        pass

    def setblocking(self, blocking):
        pass

    def recv(self, count):
        end = min(len(self.data), self.offset + min(count, self.chunk))
        data = self.data[self.offset:end]
        self.offset = end
        return data


class TransportTests(unittest.TestCase):
    def test_linear_search_and_coalesced_next_frame(self):
        first = b'{"data":"' + b'x' * (m.MAX_MESSAGE - 11) + b'"}'
        self.assertEqual(len(first), m.MAX_MESSAGE)
        c = m.QMPClient(Fragmented(first + b'\n{"next":1}\n'))
        c.buffer = CountingBuffer()
        deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + 5
        self.assertEqual(c.message(deadline), json.loads(first))
        self.assertEqual(c.message(deadline), {'next': 1})
        self.assertLessEqual(c.buffer.searched, len(first) + 100)
        # Also exercise an actual coalesced pair within one recv.
        c = m.QMPClient(Fragmented(b'{"a":1}\n{"b":2}\n'))
        self.assertEqual(c.message(deadline), {'a': 1})
        self.assertEqual(c.message(deadline), {'b': 2})

    def test_exact_and_over_limit(self):
        first = b'{"data":"' + b'x' * (m.MAX_MESSAGE - 11) + b'"}'
        for data, valid in ((first+b'\n', True), (first+b' \n', False),
                            (b'x'*(m.MAX_MESSAGE+1), False)):
            c = m.QMPClient(Fragmented(data, 4096))
            deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + 5
            if valid:
                self.assertEqual(c.message(deadline), json.loads(first))
            else:
                with self.assertRaises(m.QMPError):
                    c.message(deadline)

    def test_wait_expiry_prevents_more_bytes(self):
        now = [0.0]
        class Channel:
            def __init__(self):
                self.sent = bytearray()
                self.calls = 0

            def setblocking(self, blocking):
                pass

            def settimeout(self, timeout):
                pass

            def sendall(self, data):
                now[0] = 10.
                self.sent.extend(data)

            def send(self, data):
                self.calls += 1
                if self.calls == 1:
                    self.sent.extend(data[:5])
                    return 5
                raise BlockingIOError

            def recv(self, count):
                return b'{"id":1,"return":{}}\n'

        class Poller:
            def register(self, *args):
                pass

            def poll(self, ms):
                now[0] = 10.
                return [(1, 4)]

        ch = Channel()
        c = m.QMPClient(ch)
        with patch.object(m.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(select, 'poll', return_value=Poller()):
            with self.assertRaises(m.QMPError):
                c.request('system_reset', 1.)
        self.assertEqual(bytes(ch.sent), b'{"exe')

    def test_real_socket_exchange_and_wait_timeout(self):
        a, b = socket.socketpair()
        b.settimeout(1)
        c = m.QMPClient(a, timeout=.15)
        c.ready = True
        errors = []
        def peer():
            try:
                with b, b.makefile('rb') as stream:
                    for line in stream:
                        req = json.loads(line)
                        result = {'status': 'running', 'running': True} if req['execute'] == 'query-status' else {}
                        for chunk in (b'{"id":', str(req['id']).encode(), b',"return":',
                                      json.dumps(result).encode(), b'}\r\n'):
                            b.sendall(chunk)
            except BaseException as ex:
                errors.append(ex)
        t = threading.Thread(target=peer)
        t.start()
        try:
            self.assertEqual(c.action('reset'), {'status': 'reset-requested'})
        finally:
            c.close()
            t.join(2)
        self.assertFalse(t.is_alive())
        self.assertEqual(errors, [])
        a, b = socket.socketpair()
        with a, b:
            c = m.QMPClient(a, timeout=.05)
            with self.assertRaises(m.QMPError):
                c.action('status')
            self.assertTrue(c.closed)


    def test_real_full_send_queue_expires_without_command_bytes(self):
        a, b = socket.socketpair()
        with a, b:
            a.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
            c = m.QMPClient(a, timeout=.05)
            c.ready = True
            count = 0
            a.setblocking(False)
            while True:
                try:
                    count += a.send(b'x'*4096)
                except BlockingIOError:
                    break
            self.assertGreater(count, 0)
            start = time.monotonic()
            with self.assertRaises(m.QMPError):
                c.action('reset')
            self.assertLess(time.monotonic()-start, 1.0)
            self.assertTrue(c.closed)
            b.settimeout(1)
            data = bytearray()
            while True:
                chunk = b.recv(8192)
                if not chunk:
                    break
                data.extend(chunk)
            self.assertEqual(data, b'x'*count)


if __name__ == '__main__':
    unittest.main()
