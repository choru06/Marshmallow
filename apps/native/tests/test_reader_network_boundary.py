"""Exercise the real HTTP response parser with local wire-format fixtures."""
import http.client
import io
import unittest
from unittest.mock import Mock, patch

from apps.native import reader_network as network

URL = 'https://example.org/feed'
BODY = b'<rss><channel><title>Feed</title></channel></rss>'


class WireSocket:
    def __init__(self, data):
        self.data = data

    def makefile(self, mode):
        return io.BytesIO(self.data)


def response(headers=b'', body=BODY, version=b'1.1'):
    data = b'HTTP/' + version + b' 200 OK\r\n' + headers + b'\r\n' + body
    result = http.client.HTTPResponse(WireSocket(data))
    result.begin()
    return result


class ReaderNetworkBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]
        self.dns = self.enterContext(patch.object(network, 'resolve'))
        self.transport = self.enterContext(patch.object(network, 'PinnedHTTPS'))
        self.conn = self.transport.return_value
        self.parser = self.enterContext(patch.object(network, 'parse_feed', return_value=('Feed', [], False)))
        self.enterContext(patch.object(network.time, 'clock_gettime', side_effect=lambda _: self.now[0]))
        self.enterContext(patch.object(network.time, 'monotonic', return_value=100.0))

    def test_ambiguous_or_unsupported_framing_never_reaches_parser(self):
        chunked = b'%x\r\n' % len(BODY) + BODY + b'\r\n0\r\n\r\n'
        for headers, body, version in (
            (b'Transfer-Encoding: chunked\r\nContent-Length: %d\r\n' % len(BODY), chunked, b'1.1'),
            (b'Transfer-Encoding: gzip\r\n', BODY, b'1.1'),
            (b'Content-Length: +%d\r\n' % len(BODY), BODY, b'1.1'),
            (b'Transfer-Encoding: chunked\r\n', chunked, b'1.0'),
            (b'Content-Length: %d\r\nContent-Length: %d\r\n' % (len(BODY), len(BODY)+1), BODY, b'1.1'),
        ):
            with self.subTest(headers=headers, version=version):
                self.conn.reset_mock()
                self.parser.reset_mock()
                self.conn.getresponse.return_value = response(headers, body, version)
                with self.assertRaises(ValueError):
                    network.fetch_feed(URL)
                self.parser.assert_not_called()
                self.conn.close.assert_called_once_with()

    def test_normal_fixed_chunked_and_close_delimited_responses(self):
        chunked = b'%x\r\n' % len(BODY) + BODY + b'\r\n0\r\n\r\n'
        for headers, body in ((b'Content-Length: %d\r\n' % len(BODY), BODY),
                              (b'Transfer-Encoding: chunked\r\n', chunked), (b'', BODY)):
            with self.subTest(headers=headers):
                self.parser.reset_mock()
                self.conn.getresponse.return_value = response(headers, body)
                self.assertEqual(network.fetch_feed(URL), ('Feed', [], False))
                self.parser.assert_called_once_with(BODY, URL)

    def test_expiry_during_dns_prevents_network_dispatch(self):
        def dns(_, deadline):
            self.now[0] = 120
            return None
        self.dns.side_effect = dns
        self.conn.getresponse.return_value = response()
        with self.assertRaisesRegex(TimeoutError, 'feed-time-limit'):
            network.fetch_feed(URL)
        self.transport.assert_not_called()
        self.parser.assert_not_called()

    def test_late_request_headers_body_and_eof_are_rejected(self):
        for phase in ('request', 'headers', 'body', 'eof'):
            with self.subTest(phase=phase):
                self.now[0] = 100
                self.conn.reset_mock(side_effect=True)
                self.parser.reset_mock()
                wire = response()
                if phase == 'request':
                    self.conn.request.side_effect = lambda *a, **k: self.now.__setitem__(0, 120)
                if phase == 'headers':
                    def headers():
                        self.now[0] = 120
                        return wire
                    self.conn.getresponse.side_effect = headers
                else:
                    self.conn.getresponse.return_value = wire
                original = wire.read1
                def read(size):
                    data = original(size)
                    if phase == 'body' and data or phase == 'eof' and not data:
                        self.now[0] = 120
                    return data
                wire.read1 = read
                with self.assertRaisesRegex(TimeoutError, 'feed-time-limit'):
                    network.fetch_feed(URL)
                self.parser.assert_not_called()
                self.conn.close.assert_called_once_with()
                wire.close()

    def test_expiry_during_parsing_discards_result(self):
        self.conn.getresponse.return_value = response()
        def parse(*args):
            self.now[0] = 120
            return ('Feed', [], False)
        self.parser.side_effect = parse
        with self.assertRaisesRegex(TimeoutError, 'feed-time-limit'):
            network.fetch_feed(URL)
        self.conn.close.assert_called_once_with()
