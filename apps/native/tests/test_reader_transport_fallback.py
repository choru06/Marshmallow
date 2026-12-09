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
            conn = network.PinnedHTTPS('example.org', network.resolve('example.org'))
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
            conn = network.PinnedHTTPS('example.org', network.resolve('example.org'))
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

    def test_late_eof(self):
        class Response(BytesIO):
            status = 200

            def getheader(self, name, default=None):
                return default

        with patch.object(network, 'resolve'), patch.object(network, 'PinnedHTTPS') as transport, \
                patch.object(network.time, 'monotonic', side_effect=[0, 1, 21, 21]), \
                patch.object(network, 'parse_feed') as parse:
            transport.return_value.getresponse.return_value = Response(b'')
            with self.assertRaises(TimeoutError):
                network.fetch_feed('https://example.org/feed')
            parse.assert_not_called()
            transport.return_value.close.assert_called_once()
