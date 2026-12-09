"""Absolute fetch deadline, including HTTP header and chunk framing reads."""
import socket
from threading import Thread
import time
import unittest
from unittest.mock import Mock, call, patch

from apps.native import reader_network as network

URL = 'https://example.org/feed'
RSS = b'<rss><channel><title>Example</title></channel></rss>'


def headers(extra):
    return b'HTTP/1.1 200 OK\r\n' + extra + b'\r\n'


class ReaderDeadlineTests(unittest.TestCase):
    def fetch(self, parts, interval=0, budget=2):
        client, server = socket.socketpair()
        errors = []

        def respond():
            try:
                with server:
                    server.settimeout(2)
                    request = b''
                    while b'\r\n\r\n' not in request:
                        chunk = server.recv(4096)
                        if not chunk:
                            return
                        request += chunk
                    for index, data in enumerate(parts):
                        if index:
                            time.sleep(interval)
                        server.sendall(data)
            except (BrokenPipeError, ConnectionResetError):
                pass  # expected when client expires before complete response
            except BaseException as error:
                errors.append(error)

        worker = Thread(target=respond)
        worker.start()

        def connect(conn):
            conn.sock = client
            client.settimeout(2)

        try:
            with patch.object(network, 'FETCH_TIMEOUT', budget, create=True), \
                    patch.object(network, 'resolve', return_value=None), \
                    patch.object(network.PinnedHTTPS, 'connect', connect):
                return network.fetch_feed(URL)
        finally:
            client.close()
            worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(errors, [])

    def test_header_trickle_cannot_extend_fetch_deadline(self):
        parts = [b'HTTP/1.1 200 OK\r\nX-First: ', b'a\r\nX-Second: ',
                 b'b\r\nContent-Length: ' + str(len(RSS)).encode() + b'\r\n\r\n' + RSS]
        with self.assertRaises(TimeoutError):
            self.fetch(parts, interval=0.12, budget=0.18)

    def test_chunk_framing_trickle_cannot_extend_fetch_deadline(self):
        parts = [headers(b'Transfer-Encoding: chunked\r\n') + b'1', b';x=a',
                 b'\r\n' + RSS[:1] + b'\r\n' + hex(len(RSS)-1)[2:].encode()
                 + b'\r\n' + RSS[1:] + b'\r\n0\r\n\r\n']
        with self.assertRaises(TimeoutError):
            self.fetch(parts, interval=0.12, budget=0.18)

    def test_fixed_chunked_and_close_delimited_responses(self):
        for framing, body in (
                (b'Content-Length: ' + str(len(RSS)).encode() + b'\r\n', RSS),
                (b'Transfer-Encoding: chunked\r\n', hex(len(RSS))[2:].encode() + b'\r\n' + RSS + b'\r\n0\r\n\r\n'),
                (b'', RSS)):
            with self.subTest(framing=framing):
                result = self.fetch([headers(b'Connection: close\r\n' + framing) + body])
                self.assertEqual(result, ('Example', [], False))

    def test_tcp_tls_and_request_share_remaining_budget(self):
        now = [100.0]
        raw, wrapped, context = Mock(), Mock(), Mock()
        def connect(address):
            now[0] = 105.0
        def wrap(sock, *, server_hostname):
            self.assertIs(sock, raw)
            self.assertEqual(server_hostname, 'example.org')
            now[0] = 109.0
            return wrapped
        raw.connect.side_effect = connect
        context.wrap_socket.side_effect = wrap
        row = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('8.8.8.8', 443))
        with patch.object(network.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(network.socket, 'socket', return_value=raw), \
                patch.object(network.ssl, 'create_default_context', return_value=context):
            conn = network.PinnedHTTPS('example.org', row, 110.0)
            try:
                conn.connect()
                self.assertIs(conn.sock, wrapped)
                self.assertEqual(raw.settimeout.call_args_list, [call(8), call(5.0)])
                wrapped.settimeout.assert_called_once_with(1.0)
            finally:
                conn.close()
        wrapped.close.assert_called_once_with()

    def test_expired_tls_handshake_closes_wrapped_socket(self):
        now = [100.0]
        raw, wrapped, context = Mock(), Mock(), Mock()
        def wrap(sock, **kwargs):
            now[0] = 110.0
            return wrapped
        context.wrap_socket.side_effect = wrap
        row = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('8.8.8.8', 443))
        with patch.object(network.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(network.socket, 'socket', return_value=raw), \
                patch.object(network.ssl, 'create_default_context', return_value=context):
            conn = network.PinnedHTTPS('example.org', row, 110.0)
            with self.assertRaises(TimeoutError):
                conn.connect()
            self.assertIsNone(conn.sock)
        wrapped.close.assert_called_once_with()
