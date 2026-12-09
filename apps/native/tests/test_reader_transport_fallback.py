# SPDX-License-Identifier: MIT
import socket
import ssl
import unittest
from io import BytesIO
from unittest.mock import Mock, patch

from apps.native import reader_network as network

A = (socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('2606:4700:4700::1111', 443, 0, 0))
B = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('8.8.8.8', 443))


class ReaderTransportFallback(unittest.TestCase):
    def test_fallback(self):
        first, second, secured = Mock(), Mock(), Mock()
        first.connect.side_effect = OSError('unreachable')
        with patch.object(network.socket, 'getaddrinfo', return_value=[A, B]), \
                patch.object(network.socket, 'socket', side_effect=[first, second]), \
                patch.object(network.ssl, 'create_default_context') as context:
            context.return_value.wrap_socket.return_value = secured
            conn = network.PinnedHTTPS('example.org', network.resolve('example.org'), network.time.clock_gettime(network.time.CLOCK_BOOTTIME) + 20)
            conn.connect()
            first.close.assert_called_once()
            second.connect.assert_called_once_with(B[4])
            context.return_value.wrap_socket.assert_called_once_with(second, server_hostname='example.org')
            self.assertIs(conn.sock, secured)

    def test_tls_never_fallback(self):
        first = Mock()
        with patch.object(network.socket, 'getaddrinfo', return_value=[A, B]), \
                patch.object(network.socket, 'socket', return_value=first) as sockets, \
                patch.object(network.ssl, 'create_default_context') as context:
            context.return_value.wrap_socket.side_effect = ssl.SSLCertVerificationError('bad cert')
            conn = network.PinnedHTTPS('example.org', network.resolve('example.org'), network.time.clock_gettime(network.time.CLOCK_BOOTTIME) + 20)
            with self.assertRaises(ssl.SSLCertVerificationError):
                conn.connect()
            sockets.assert_called_once()
            first.close.assert_called_once()

    def test_mixed_rejected(self):
        with patch.object(network.socket, 'getaddrinfo', return_value=[A, (2, 1, 6, '', ('127.0.0.1', 443))]):
            with self.assertRaisesRegex(ValueError, 'non-public'):
                network.resolve('example.org')

    def test_dedup(self):
        with patch.object(network.socket, 'getaddrinfo', return_value=[A, A, B]):
            self.assertEqual(network.resolve('example.org'), (A, B))

    def test_tcp_fallback_shares_budget_and_preserves_stage_deadline(self):
        now = [100.0]
        first, second, secured = Mock(), Mock(), Mock()

        def unavailable(address):
            now[0] += 4.0
            raise TimeoutError('unreachable')

        first.connect.side_effect = unavailable
        with patch.object(network.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(network.socket, 'socket', side_effect=[first, second]), \
                patch.object(network.ssl, 'create_default_context') as context:
            context.return_value.wrap_socket.return_value = secured
            conn = network.PinnedHTTPS('example.org', (A, B), 120.0)
            conn.connect()
            self.addCleanup(conn.close)
            self.assertEqual(first.settimeout.call_args_list[0].args, (4.0,))
            self.assertEqual(second.settimeout.call_args_list[0].args, (4.0,))
            self.assertIs(conn.sock, secured)
            self.assertEqual(secured.settimeout.call_args.args, (8,))

    def test_suspend_during_tcp_failure_prevents_next_address(self):
        now = [100.0]
        first = Mock()

        def expired(address):
            now[0] = 121.0
            raise OSError('unreachable after suspend')

        first.connect.side_effect = expired
        with patch.object(network.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(network.socket, 'socket', return_value=first) as sockets, \
                patch.object(network.ssl, 'create_default_context') as context:
            conn = network.PinnedHTTPS('example.org', (A, B), 120.0)
            with self.assertRaisesRegex(TimeoutError, 'feed-time-limit'):
                conn.connect()
            sockets.assert_called_once()
            first.close.assert_called_once()
            context.return_value.wrap_socket.assert_not_called()
            self.assertIsNone(conn.sock)

    def test_late_eof(self):
        now = [0.0]

        class Response(BytesIO):
            status = 200

            def read1(self, size=-1):
                now[0] = 21.0
                return super().read1(size)

            def getheader(self, name, default=None):
                return default

        with patch.object(network, 'resolve'), patch.object(network, 'PinnedHTTPS') as transport, \
                patch.object(network.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                patch.object(network, 'parse_feed') as parse:
            transport.return_value.getresponse.return_value = Response(b'')
            with self.assertRaises(TimeoutError):
                network.fetch_feed('https://example.org/feed')
            parse.assert_not_called()
            transport.return_value.close.assert_called_once()
