"""Explicit HTTPS fetch, public resolved addresses only, no redirects/proxies."""
import http.client
import ipaddress
import socket
import ssl
import time
from urllib.parse import urlsplit
from .reader_core import https_url, MAX_FEED, parse_feed


def public_address(value):
    ip = ipaddress.ip_address(value)
    if ip.version == 6 and (ip not in ipaddress.ip_network('2000::/3') or ip.sixtofour or ip.teredo):
        return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local) and not getattr(ip, 'ipv4_mapped', None)


def resolve(host):
    rows = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    if not rows or len(rows) > 32 or any(not public_address(row[4][0]) for row in rows):
        raise ValueError('non-public-address')
    return rows[0]


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, row):
        super().__init__(host, 443, timeout=8, context=ssl.create_default_context())
        self.row = row

    def connect(self):
        family, kind, proto, _, address = self.row
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(8)
            sock.connect(address)
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def _deadline_check(deadline):
    if time.clock_gettime(time.CLOCK_BOOTTIME) >= deadline:
        raise TimeoutError('feed-time-limit')


def _body_length(response):
    # Reject ambiguous framing before asking http.client to read the body.
    # getheader joins duplicate fields with a comma, which is also rejected.
    transfer = response.getheader('Transfer-Encoding')
    length = response.getheader('Content-Length')
    if transfer is not None and (transfer.lower() != 'chunked' or length is not None):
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
    deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + 20
    row = resolve(url.hostname)
    _deadline_check(deadline)
    conn = PinnedHTTPS(url.hostname, row)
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
        _deadline_check(deadline)
        result = parse_feed(bytes(data), url.geturl())
        _deadline_check(deadline)
        return result
    finally:
        conn.close()
