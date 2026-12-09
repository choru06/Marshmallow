"""Strict HTTP chunk framing, exercised without a public network."""
import http.client
import io
import socket
import threading
import unittest
from unittest.mock import patch
from apps.native import reader_network as network

BODY = b'<rss><channel><title>Feed</title></channel></rss>'
PREFIX = b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n'
CHUNK = b'%x\r\n' % len(BODY) + BODY


class Wire:
    def __init__(self, data):
        self.data = data

    def makefile(self, mode):
        return io.BytesIO(self.data)


def read(data):
    with network.FeedResponse(Wire(PREFIX + data)) as response:
        response.begin()
        out = bytearray()
        while True:
            part = response.read1(7)
            if not part:
                return bytes(out)
            out.extend(part)


class ChunkTests(unittest.TestCase):
    def test_valid(self):
        for data in (CHUNK+b'\r\n0\r\n\r\n',
                     b'%X;x=y\r\n'%len(BODY)+BODY+b'\r\n0\r\nX-Checksum: x\r\n\r\n',
                     b'1\r\n'+BODY[:1]+b'\r\n%x\r\n'%(len(BODY)-1)+BODY[1:]+b'\r\n0\r\n\r\n'):
            self.assertEqual(read(data), BODY)

    def test_malformed(self):
        for data in (CHUNK+b'XX0\r\n\r\n', CHUNK+b'\r\n0\r\n',
                     CHUNK+b'\r\n0\r\nX: y\r\n',
                     b'+%x\r\n'%len(BODY)+BODY+b'\r\n0\r\n\r\n',
                     b'%x\n'%len(BODY)+BODY+b'\r\n0\r\n\r\n',
                     CHUNK+b'\r\n0\r\n\n', CHUNK+b'\r\n0\r\nBad Trailer\r\n\r\n'):
            with self.subTest(data=data), self.assertRaises((ValueError, http.client.IncompleteRead)):
                read(data)

    def test_limits(self):
        for tail in (b'X: a\r\n'*(network.MAX_TRAILER_FIELDS+1)+b'\r\n',
                     b'X: '+b'a'*network.MAX_CHUNK_LINE+b'\r\n\r\n',
                     (b'X: '+b'a'*8000+b'\r\n')*9+b'\r\n'):
            with self.subTest(length=len(tail)), self.assertRaises(ValueError):
                read(CHUNK+b'\r\n0\r\n'+tail)
        with self.assertRaisesRegex(ValueError, 'feed-limit'):
            read(b'%x\r\n' % (network.MAX_FEED+1))

    def test_real_socket(self):
        for tail, valid in ((b'\r\n0\r\n\r\n', True), (b'\r\n0\r\n', False)):
            a, b = socket.socketpair()
            a.settimeout(1)
            def send():
                with b:
                    b.sendall(PREFIX+CHUNK+tail)
            worker = threading.Thread(target=send)
            worker.start()
            try:
                with a, network.FeedResponse(a) as response:
                    response.begin()
                    if valid:
                        self.assertEqual(response.read(), BODY)
                    else:
                        with self.assertRaises(ValueError):
                            response.read()
            finally:
                worker.join(2)
            self.assertFalse(worker.is_alive())

    def test_fetch_rejects_incomplete_before_parser(self):
        a, b = socket.socketpair()
        errors = []
        def peer():
            try:
                with b:
                    b.settimeout(2)
                    request = bytearray()
                    while b'\r\n\r\n' not in request:
                        data = b.recv(4096)
                        if not data:
                            return
                        request.extend(data)
                    b.sendall(PREFIX+CHUNK+b'\r\n0\r\n')
            except BaseException as error:
                errors.append(error)
        worker = threading.Thread(target=peer)
        worker.start()
        def connect(conn):
            conn.sock = a
        try:
            with patch.object(network, 'resolve', return_value=()), \
                 patch.object(network.PinnedHTTPS, 'connect', connect), \
                 patch.object(network, 'parse_feed') as parse:
                with self.assertRaisesRegex(ValueError, 'invalid-chunk-trailer'):
                    network.fetch_feed('https://example.org/feed')
                parse.assert_not_called()
        finally:
            a.close()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
