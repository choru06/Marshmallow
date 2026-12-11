"""Real HTTP response parser with synthetic wire data and an injected clock."""
import http.client
from io import BytesIO
import unittest
from unittest.mock import patch

from apps.native import reader_network as network

URL = 'https://example.org/feed'
RSS = b'<rss><channel><title>Example</title><item><guid>1</guid><title>First</title></item></channel></rss>'


class WireSocket:
    def __init__(self, wire):
        self.wire = wire

    def makefile(self, mode):
        return BytesIO(self.wire)


def response(headers, body):
    result = http.client.HTTPResponse(WireSocket(b'HTTP/1.1 200 OK\r\n' + headers + b'\r\n' + body))
    result.begin()
    return result


def chunked(body):
    return b'%x\r\n' % len(body) + body + b'\r\n0\r\n\r\n'


class TransportBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.dns = self.enterContext(patch.object(network, 'resolve', return_value=object()))
        self.transport = self.enterContext(patch.object(network, 'PinnedHTTPS'))
        self.conn = self.transport.return_value
        self.enterContext(patch.object(network.time, 'monotonic', side_effect=lambda: self.now))
        self.boot = self.enterContext(patch.object(network.time, 'clock_gettime', side_effect=lambda clock: self.now))

    def fetch(self, headers, body):
        self.conn.getresponse.return_value = response(headers, body)
        return network.fetch_feed(URL)

    def test_valid_framing_modes(self):
        for headers, body in ((b'Content-Length: %d\r\n' % len(RSS), RSS),
                              (b'Transfer-Encoding: chunked\r\n', chunked(RSS)),
                              (b'Connection: close\r\n', RSS)):
            with self.subTest(headers=headers):
                title, rows, limited = self.fetch(headers, body)
                self.assertEqual((title, rows[0]['title'], limited), ('Example', 'First', False))
                self.assertTrue(self.conn.getresponse.return_value.isclosed())
        self.assertEqual(self.conn.close.call_count, 3)

    def test_ambiguous_or_unsupported_framing_is_rejected(self):
        for headers, body in (
            (b'Transfer-Encoding: chunked\r\nContent-Length: %d\r\n' % len(RSS), chunked(RSS)),
            (b'Transfer-Encoding: gzip\r\n', RSS),
            (b'Transfer-Encoding: chunked\r\nTransfer-Encoding: gzip\r\n', chunked(RSS)),
            (b'Content-Length: +%d\r\n' % len(RSS), RSS),
        ):
            with self.subTest(headers=headers), self.assertRaises(ValueError):
                self.fetch(headers, body)
        self.assertEqual(self.conn.close.call_count, 4)

    def test_expired_resolution_never_dispatches_request(self):
        def late_resolve(host, deadline):
            self.now = 120.0
            return object()
        self.dns.side_effect = late_resolve
        self.conn.getresponse.return_value = response(b'Connection: close\r\n', RSS)
        with self.assertRaises(TimeoutError):
            network.fetch_feed(URL)
        self.transport.assert_not_called()
        self.conn.request.assert_not_called()

    def test_expiry_during_final_read_rejects_complete_xml(self):
        wire = response(b'Connection: close\r\n', RSS)
        read = wire.read1
        def read_then_expire(n):
            data = read(n)
            if not data:
                self.now = 120.0
            return data
        wire.read1 = read_then_expire
        self.conn.getresponse.return_value = wire
        with self.assertRaises(TimeoutError):
            network.fetch_feed(URL)
        self.conn.close.assert_called_once_with()

    def test_expiry_during_decode_rejects_result(self):
        parser = network.parse_feed
        def parse_then_expire(raw, url):
            result = parser(raw, url)
            self.now = 120.0
            return result
        with patch.object(network, 'parse_feed', side_effect=parse_then_expire):
            with self.assertRaises(TimeoutError):
                self.fetch(b'Content-Length: %d\r\n' % len(RSS), RSS)
        self.conn.close.assert_called_once_with()

    def test_clock_failure_never_resolves(self):
        self.boot.side_effect = OSError('clock unavailable')
        self.conn.getresponse.return_value = response(b'Connection: close\r\n', RSS)
        with self.assertRaises(OSError):
            network.fetch_feed(URL)
        self.dns.assert_not_called()
