"""Explicit HTTPS fetch, public resolved addresses only, no redirects/proxies."""
import http.client
import io
import ipaddress
import json
import re
import socket
import ssl
import subprocess
import sys
import time
from threading import Lock
from urllib.parse import urlsplit
from .reader_core import https_url, MAX_FEED, parse_feed

FETCH_TIMEOUT = 20
IO_TIMEOUT = 8
DNS_REAP_TIMEOUT = 0.25
MAX_CHUNK_LINE = 8192
MAX_TRAILER_BYTES = 65536
MAX_TRAILER_FIELDS = 100


def public_address(value):
    ip = ipaddress.ip_address(value)
    if ip.version == 6 and (ip not in ipaddress.ip_network('2000::/3') or ip.sixtofour or ip.teredo):
        return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local) and not getattr(ip, 'ipv4_mapped', None)


# getaddrinfo can block in libc/NSS independently of socket timeouts. A
# worker thread cannot interrupt it, including when the Qt host shuts down.
# Resolve in a short-lived interpreter, retaining the system NSS resolver.
_RESOLVER_CODE = """import json, socket, sys
rows = socket.getaddrinfo(sys.argv[1], 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
print(json.dumps(rows if len(rows) <= 32 else []))
"""


# Reserve admission before spawning. Keep unreaped resolvers tracked even
# when SIGKILL is pending in uninterruptible kernel I/O. The same lock
# protects both active lookups and the cleanup registry.
_RESOLVER_SLOT = Lock()
_UNREAPED_RESOLVERS = set()


def _check_resolver_cleanup():
    for child in tuple(_UNREAPED_RESOLVERS):
        if child.poll() is not None:
            _UNREAPED_RESOLVERS.remove(child)
    if _UNREAPED_RESOLVERS:
        raise TimeoutError('feed-dns-cleanup-timeout')


def _retire_resolver(child):
    try:
        if child.poll() is None:
            try:
                child.kill()
                child.wait(timeout=DNS_REAP_TIMEOUT)
            except subprocess.TimeoutExpired as error:
                raise TimeoutError('feed-dns-cleanup-timeout') from error
            finally:
                if child.poll() is None:
                    _UNREAPED_RESOLVERS.add(child)
    finally:
        child.stdout.close()


def _lookup(host, deadline):
    _deadline_check(deadline)
    # Do not queue behind a stalled resolver, or admit two children through
    # an empty cleanup registry. Release the slot on every failure path.
    if not _RESOLVER_SLOT.acquire(blocking=False):
        raise TimeoutError('feed-dns-busy')
    try:
        _check_resolver_cleanup()
        _deadline_check(deadline)
        # Popen.__exit__ can wait indefinitely. Own the child and pipe.
        child = subprocess.Popen([sys.executable, '-I', '-S', '-c', _RESOLVER_CODE, host],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL)
        try:
            # Short waits observe CLOCK_BOOTTIME after suspend.
            while True:
                try:
                    output, _ = child.communicate(timeout=min(0.25, _deadline_check(deadline)))
                    break
                except subprocess.TimeoutExpired:
                    continue
            _deadline_check(deadline)
        finally:
            _retire_resolver(child)
        if child.returncode != 0:
            raise OSError('feed-dns-failed')
        return tuple((family, kind, proto, name, tuple(address))
                     for family, kind, proto, name, address in json.loads(output))
    finally:
        _RESOLVER_SLOT.release()


def resolve(host, deadline=None):
    if deadline is None:
        deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + FETCH_TIMEOUT
    rows = _lookup(host, deadline)
    if not rows or len(rows) > 32 or any(not public_address(row[4][0]) for row in rows):
        raise ValueError('non-public-address')
    # Validate the entire DNS answer before trying any address.
    return tuple(dict.fromkeys(rows))


class _DeadlineReader(io.RawIOBase):
    """Apply the remaining budget to each underlying HTTP receive."""
    def __init__(self, sock, deadline):
        super().__init__()
        self.sock = sock
        self.deadline = deadline
        # Retain the socket's file reference: HTTPConnection closes its own
        # socket when a response has Connection: close.
        self.raw = sock.makefile('rb', buffering=0)

    def readable(self):
        return True

    def readinto(self, buffer):
        self.sock.settimeout(_deadline_check(self.deadline))
        count = self.raw.readinto(buffer)
        _deadline_check(self.deadline)
        return count

    def close(self):
        if not self.closed:
            try:
                raw = getattr(self, 'raw', None)
                if raw is not None:
                    raw.close()
            finally:
                super().close()


class _ResponseSocket:
    def __init__(self, sock, deadline):
        self.sock = sock
        self.deadline = deadline

    def makefile(self, mode):
        # HTTPResponse reads status, headers, chunk sizes, trailers and body
        # through this buffer. Checking only body chunks misses slow headers.
        return io.BufferedReader(_DeadlineReader(self.sock, self.deadline))


class FeedResponse(http.client.HTTPResponse):
    """Require complete chunk framing before a feed can be published."""

    def _read_next_chunk_size(self):
        line = self.fp.readline(MAX_CHUNK_LINE + 1)
        if len(line) > MAX_CHUNK_LINE or not line.endswith(b'\r\n'):
            raise ValueError('invalid-chunk-size')
        size, sep, extension = line[:-2].partition(b';')
        if sep:
            size = size.rstrip(b' \t')
        if (not re.fullmatch(rb'[0-9A-Fa-f]{1,16}', size)
                or any(c < 32 and c != 9 or c == 127 for c in extension)):
            raise ValueError('invalid-chunk-size')
        count = int(size, 16)
        if count > MAX_FEED:
            raise ValueError('feed-limit')
        return count

    def _read_and_discard_trailer(self):
        total = fields = 0
        while True:
            line = self.fp.readline(min(MAX_CHUNK_LINE, MAX_TRAILER_BYTES-total) + 1)
            total += len(line)
            if total > MAX_TRAILER_BYTES or len(line) > MAX_CHUNK_LINE or not line.endswith(b'\r\n'):
                raise ValueError('invalid-chunk-trailer')
            if line == b'\r\n':
                return
            fields += 1
            name, sep, value = line[:-2].partition(b':')
            if (fields > MAX_TRAILER_FIELDS or not sep
                    or not re.fullmatch(rb"[!#$%&'*+.^_\x60|~0-9A-Za-z-]+", name)
                    or any(c < 32 and c != 9 or c == 127 for c in value)):
                raise ValueError('invalid-chunk-trailer')

    def _get_chunk_left(self):
        # http.client otherwise discards two arbitrary bytes after a chunk
        # and accepts EOF in place of the final empty trailer line.
        left = self.chunk_left
        if not left:
            if left is not None and self._safe_read(2) != b'\r\n':
                raise ValueError('invalid-chunk-delimiter')
            left = self._read_next_chunk_size()
            if left == 0:
                self._read_and_discard_trailer()
                self._close_conn()
                left = None
            self.chunk_left = left
        return left


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, rows, deadline):
        super().__init__(host, 443, timeout=IO_TIMEOUT, context=ssl.create_default_context())
        # Accept the original single-row constructor used by existing callers.
        self.rows = (rows,) if rows and isinstance(rows[0], int) else rows
        self.deadline = deadline

    def response_class(self, sock, *args, **kwargs):
        return FeedResponse(_ResponseSocket(sock, self.deadline), *args, **kwargs)

    def connect(self):
        _deadline_check(self.deadline)
        connect_deadline = min(self.deadline, time.clock_gettime(time.CLOCK_BOOTTIME) + IO_TIMEOUT)
        last_error = None
        for index, (family, kind, proto, _, address) in enumerate(self.rows):
            remaining = connect_deadline - time.clock_gettime(time.CLOCK_BOOTTIME)
            if remaining <= 0:
                break
            sock = None
            try:
                sock = socket.socket(family, kind, proto)
                # Reserve a share of the TCP budget for every remaining address.
                sock.settimeout(min(_deadline_check(self.deadline),
                                    remaining / (len(self.rows) - index)))
                sock.connect(address)
            except OSError as error:
                if sock is not None:
                    sock.close()
                last_error = error
                continue
            except BaseException:
                if sock is not None:
                    sock.close()
                raise
            try:
                sock.settimeout(_deadline_check(self.deadline))
                sock = self._context.wrap_socket(sock, server_hostname=self.host)
                sock.settimeout(_deadline_check(self.deadline))
                self.sock = sock
                return
            except BaseException:
                # TLS/certificate failures must never retry another address.
                sock.close()
                raise
        _deadline_check(self.deadline)
        raise TimeoutError('feed-connect-time-limit') from last_error


def _deadline_check(deadline):
    remaining = deadline - time.clock_gettime(time.CLOCK_BOOTTIME)
    if remaining <= 0:
        raise TimeoutError('feed-time-limit')
    return min(IO_TIMEOUT, remaining)


def _body_length(response):
    # Reject ambiguous framing before asking http.client to read the body.
    # getheader joins duplicate fields with a comma, which is also rejected.
    transfer = response.getheader('Transfer-Encoding')
    length = response.getheader('Content-Length')
    # Transfer coding also requires HTTP/1.1: http.client ignores it on older
    # responses and would read the chunk framing as part of the feed.
    if transfer is not None and (transfer.lower() != 'chunked' or length is not None
                                 or response.version != 11 or not response.chunked):
        raise ValueError('unsupported-response')
    if length is None:
        return None
    length = length.strip(' \t')
    if not length.isascii() or not length.isdigit() or len(length) > 20:
        raise ValueError('unsupported-response')
    count = int(length)
    if count > MAX_FEED:
        raise ValueError('feed-limit')
    return count


def fetch_feed(url):
    url = urlsplit(https_url(url))
    deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + FETCH_TIMEOUT
    row = resolve(url.hostname, deadline)
    _deadline_check(deadline)
    conn = PinnedHTTPS(url.hostname, row, deadline)
    try:
        _deadline_check(deadline)
        path = url.path or '/'
        if url.query:
            path += '?' + url.query
        conn.request('GET', path, headers={'Accept': 'application/rss+xml, application/atom+xml, application/xml, text/xml', 'Accept-Encoding': 'identity', 'User-Agent': 'MarshmallowReader/1'})
        _deadline_check(deadline)
        with conn.getresponse() as response:
            _deadline_check(deadline)
            if response.status != 200 or response.getheader('Content-Encoding', 'identity').lower() != 'identity':
                raise ValueError('unsupported-response')
            length = _body_length(response)
            data = bytearray()
            while True:
                _deadline_check(deadline)
                chunk = response.read1(min(65536, MAX_FEED+1-len(data)))
                _deadline_check(deadline)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data)>MAX_FEED:
                    raise ValueError('feed-limit')
            if length is not None and len(data) != length:
                raise ValueError('incomplete-feed')
    finally:
        conn.close()
    # Parse after releasing the connection; a late result is still discarded.
    _deadline_check(deadline)
    result = parse_feed(bytes(data), url.geturl())
    _deadline_check(deadline)
    return result
