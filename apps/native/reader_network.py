"""Explicit HTTPS fetch, public resolved addresses only, no redirects/proxies."""
import http.client
import ipaddress
import re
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


def _check_deadline(deadline):
    if time.clock_gettime(time.CLOCK_BOOTTIME) >= deadline:
        raise TimeoutError('feed-time-limit')


def fetch_feed(url):
    url = urlsplit(https_url(url))
    # Count suspend time and reject late results at each blocking boundary.
    deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + 20
    row = resolve(url.hostname)
    _check_deadline(deadline)
    conn = PinnedHTTPS(url.hostname, row)
    try:
        _check_deadline(deadline)
        path = url.path or '/'
        if url.query:
            path += '?' + url.query
        conn.request('GET', path, headers={'Accept': 'application/rss+xml, application/atom+xml, application/xml, text/xml', 'Accept-Encoding': 'identity', 'User-Agent': 'MarshmallowReader/1'})
        _check_deadline(deadline)
        with conn.getresponse() as response:
            _check_deadline(deadline)
            if response.status != 200 or response.getheader('Content-Encoding', 'identity').lower() != 'identity':
                raise ValueError('unsupported-response')
            length = response.getheader('Content-Length')
            transfer = response.getheader('Transfer-Encoding')
            # Only the framing understood by http.client is supported. Do
            # not guess which header wins when both framing headers exist.
            if transfer is not None and (length is not None or transfer.lower() != 'chunked'
                                         or response.version != 11 or not response.chunked):
                raise ValueError('unsupported-response')
            if length is not None:
                if not re.fullmatch(r'[0-9]+', length.strip(' \t')):
                    raise ValueError('unsupported-response')
                length = int(length)
                if length > MAX_FEED:
                    raise ValueError('feed-limit')
            data = bytearray()
            while True:
                _check_deadline(deadline)
                chunk = response.read1(min(65536, MAX_FEED+1-len(data)))
                _check_deadline(deadline)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data)>MAX_FEED:
                    raise ValueError('feed-limit')
            if length is not None and len(data) != length:
                raise ValueError('incomplete-feed')
    finally:
        conn.close()
    _check_deadline(deadline)
    result = parse_feed(bytes(data), url.geturl())
    _check_deadline(deadline)
    return result
