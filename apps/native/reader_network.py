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
    # Validate the complete answer before selecting any candidate. Preserve
    # resolver order and remove duplicate socket addresses.
    return tuple(dict.fromkeys(rows))


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, rows):
        super().__init__(host, 443, timeout=8, context=ssl.create_default_context())
        self.rows = rows

    def connect(self):
        deadline = time.monotonic() + self.timeout
        last_error = None
        for index, (family, kind, proto, _, address) in enumerate(self.rows):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            # Share the TCP budget, so an unreachable first address cannot
            # consume the entire deadline. TLS failures are never retried.
            sock = None
            try:
                sock = socket.socket(family, kind, proto)
                sock.settimeout(remaining / (len(self.rows) - index))
                sock.connect(address)
            except OSError as error:
                if sock is not None:
                    sock.close()
                last_error = error
                continue
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('feed-connect-time-limit')
                sock.settimeout(remaining)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                self.sock.settimeout(self.timeout)
                return
            except BaseException:
                sock.close()
                if self.sock is not None:
                    self.sock.close()
                    self.sock = None
                raise
        raise TimeoutError('feed-connect-time-limit') from last_error


def fetch_feed(url):
    url = urlsplit(https_url(url))
    start = time.monotonic()
    conn = PinnedHTTPS(url.hostname, resolve(url.hostname))
    try:
        path = url.path or '/'
        if url.query:
            path += '?' + url.query
        conn.request('GET', path, headers={'Accept': 'application/rss+xml, application/atom+xml, application/xml, text/xml', 'Accept-Encoding': 'identity', 'User-Agent': 'MarshmallowReader/1'})
        with conn.getresponse() as response:
            if response.status != 200 or response.getheader('Content-Encoding', 'identity').lower() != 'identity':
                raise ValueError('unsupported-response')
            length = response.getheader('Content-Length')
            if length is not None and not 0 <= int(length) <= MAX_FEED:
                raise ValueError('feed-limit')
            data = bytearray()
            while True:
                if time.monotonic()-start > 20:
                    raise TimeoutError('feed-time-limit')
                chunk = response.read1(min(65536, MAX_FEED+1-len(data)))
                if time.monotonic()-start > 20:
                    raise TimeoutError('feed-time-limit')
                if not chunk:
                    break
                data.extend(chunk)
                if len(data)>MAX_FEED:
                    raise ValueError('feed-limit')
            if length is not None and len(data) != int(length):
                raise ValueError('incomplete-feed')
        return parse_feed(bytes(data), url.geturl())
    finally:
        conn.close()
