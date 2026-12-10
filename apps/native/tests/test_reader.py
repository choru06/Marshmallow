import tempfile
from io import BytesIO
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.reader_core import ReaderStore, parse_feed, https_url
from apps.native.reader_network import public_address, resolve, fetch_feed

URL = 'https://example.org/feed'
RSS = b'''<rss version="2.0"><channel><title>Example</title><item><guid>1</guid><title>First</title><link>https://example.org/one</link><description>&lt;p&gt;Hello&lt;/p&gt;&lt;script&gt;bad&lt;/script&gt;</description></item></channel></rss>'''
ATOM = b'''<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom</title><entry><id>id1</id><title>Title</title><link href="/entry"/><summary type="html">&lt;b&gt;Body&lt;/b&gt;</summary></entry></feed>'''


class ReaderTests(unittest.TestCase):
    def test_rss_and_atom(self):
        title, rows, truncated = parse_feed(RSS, URL)
        self.assertEqual((title, rows[0]['body'], truncated), ('Example','Hello',False))
        title, rows, _ = parse_feed(ATOM, URL)
        self.assertEqual((title, rows[0]['link'], rows[0]['body']), ('Atom','https://example.org/entry','Body'))

    def test_atom_inherits_xml_base_without_changing_fallback_identity(self):
        raw = b'''<feed xmlns="http://www.w3.org/2005/Atom" xml:base="https://news.example.org/posts/">
        <title>Atom</title><entry xml:base="2026/"><title>Title</title>
        <link rel="self" href="/self"/><link xml:base="../archive/" href="article"/>
        <summary>Body</summary></entry></feed>'''
        import hashlib
        row = parse_feed(raw, URL)[1][0]
        self.assertEqual(row['link'], 'https://news.example.org/posts/archive/article')
        self.assertEqual(row['key'], hashlib.sha256(b'https://example.org/article').hexdigest())

    def test_atom_invalid_base_does_not_redirect_relative_link_to_feed(self):
        for base in ('http://news.example.org/', 'https://user@news.example.org/',
                     'https://news.example.org:444/'):
            raw = f'<feed xmlns="http://www.w3.org/2005/Atom" xml:base="{base}"><title>Atom</title><entry><id>id</id><title>Title</title><link href="article"/></entry></feed>'.encode()
            self.assertEqual(parse_feed(raw, URL)[1][0]['link'], '')
            absolute = raw.replace(b'href="article"', b'href="https://other.example.org/article"')
            self.assertEqual(parse_feed(absolute, URL)[1][0]['link'], 'https://other.example.org/article')

    def test_reject_xml_and_url(self):
        for raw in (b'<!DOCTYPE rss [<!ENTITY x "bad">]><rss/>', b'\x00<rss/>', b'x'*(1024*1024+1)):
            with self.assertRaises(ValueError):
                parse_feed(raw, URL)
        for url in ('http://example.org', 'https://user@example.org', 'https://example.org:444', 'https://example.org/#x', 'https://example.org/\n'):
            with self.assertRaises(ValueError):
                https_url(url)
        self.assertEqual(parse_feed(RSS.replace(b'https://example.org/one',b'javascript:bad'), URL)[1][0]['link'], '')

    def test_public_address_and_mixed_resolution(self):
        for ip in ('127.0.0.1','10.0.0.1','169.254.169.254','192.168.0.1','::1','fc00::1','ff02::1','::ffff:8.8.8.8','2002:7f00:1::1','64:ff9b::a00:1'):
            self.assertFalse(public_address(ip), ip)
        self.assertTrue(public_address('8.8.8.8'))
        rows = [(2,1,6,'',('8.8.8.8',443)),(2,1,6,'',('127.0.0.1',443))]
        with patch('apps.native.reader_network._lookup', return_value=rows):
            with self.assertRaisesRegex(ValueError, 'non-public'):
                resolve('example.org')

    def test_merge_preserves_flags_and_unsubscribe(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'private/feeds.sqlite3'
            store = ReaderStore(path)
            try:
                title, rows, _ = parse_feed(RSS, URL)
                feed = store.merge(URL,title,rows)
                aid = store.articles()[0]['id']
                store.flag(aid,'unread',False)
                store.flag(aid,'starred',True)
                rows[0]['title'] = '한글 ABC'
                store.merge(URL,title,rows,existing=True)
                self.assertEqual(store.articles(mode='unread'), [])
                self.assertEqual(store.articles(mode='starred',query='한글 abc')[0]['id'], aid)
                other = ReaderStore(path)
                try:
                    self.assertEqual(other.detail(aid)['starred'],1)
                    other.remove(feed)
                    self.assertEqual(store.articles(),[])
                    with self.assertRaisesRegex(ValueError,'feed-removed'):
                        store.merge(URL,title,rows,existing=True)
                finally:
                    other.close()
            finally:
                store.close()

    def test_limit_preserves_starred(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReaderStore(Path(tmp)/'private/feeds.sqlite3')
            try:
                title, rows, _ = parse_feed(RSS, URL)
                feed = store.merge(URL,title,rows)
                aid = store.articles()[0]['id']
                store.flag(aid,'starred',True)
                with patch('apps.native.reader_core.MAX_ARTICLES',1):
                    store.merge(URL,title,[dict(rows[0],key='new')])
                self.assertEqual([r['id'] for r in store.articles(feed)], [aid])
            finally:
                store.close()


    def test_transport_bounds_and_no_redirect(self):
        class Response(BytesIO):
            def __init__(self, data, status=200, headers=None):
                super().__init__(data)
                self.status = status
                self.headers = headers or {}

            def getheader(self, name, default=None):
                return self.headers.get(name, default)

        with patch('apps.native.reader_network.resolve') as dns, patch('apps.native.reader_network.PinnedHTTPS') as transport:
            conn = transport.return_value
            conn.getresponse.return_value = Response(RSS, headers={'Content-Length': str(len(RSS))})
            self.assertEqual(fetch_feed(URL)[0], 'Example')
            dns.assert_called_once()
            self.assertEqual(dns.call_args.args[0], 'example.org')
            self.assertIsInstance(dns.call_args.args[1], (int, float))
            self.assertEqual(conn.request.call_args.args[:2], ('GET', '/feed'))
            self.assertEqual(conn.request.call_args.kwargs['headers']['Accept-Encoding'], 'identity')
            for response in (Response(b'', 302, {'Location': 'https://127.0.0.1/'}),
                             Response(RSS, headers={'Content-Encoding': 'gzip'}),
                             Response(b'', headers={'Content-Length': '1048577'}),
                             Response(b'x'*1048577), Response(RSS, headers={'Content-Length': '9999'})):
                conn.reset_mock()
                conn.getresponse.return_value = response
                with self.assertRaises(ValueError):
                    fetch_feed(URL)
                conn.request.assert_called_once()
                conn.close.assert_called_once()


    def test_body_search_counts_and_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReaderStore(Path(tmp)/'private/feeds.sqlite3')
            try:
                title, rows, _ = parse_feed(RSS, URL)
                feed = store.merge(URL, title, rows + [dict(rows[0], key='second', title='Second', body='한글')])
                aid = store.articles(feed, query='한글', body_search=True)[0]['id']
                self.assertEqual(store.articles(feed, query='한글'), [])
                self.assertEqual(store.unread_counts()[feed], 2)
                store.flag(aid, 'starred', True)
                self.assertEqual(store.mark_read_batch([aid]), 1)
                self.assertEqual(store.unread_counts()[feed], 1)
                self.assertEqual(store.detail(aid)['starred'], 1)
                self.assertEqual(store.mark_read_batch([aid]), 0)
                with self.assertRaises(ValueError):
                    store.mark_read_batch([aid, 'invalid'])
            finally:
                store.close()

    def test_atom_xhtml_preserves_structure_and_hides_active_subtrees(self):
        raw = b'''<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom</title>
        <entry><id>1</id><title type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">Title</div></title>
        <content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml"><p>First <b>bold</b></p><p>Second<br/>third<script>hide</script> tail</p><svg xmlns="http://www.w3.org/2000/svg">hidden</svg>End</div></content></entry></feed>'''
        row = parse_feed(raw, URL)[1][0]
        self.assertEqual(row['title'], 'Title')
        self.assertEqual(row['body'], 'First bold\nSecond\nthird tail\nEnd')

    def test_atom_literal_text_and_legacy_fallback_identity(self):
        import hashlib
        raw = b'''<feed xmlns="http://www.w3.org/2005/Atom"><title>Literal &lt;title&gt;</title>
        <entry><title>&lt;b&gt;literal&lt;/b&gt;</title><summary>literal &lt;b&gt;x&lt;/b&gt; &amp; entity</summary></entry></feed>'''
        title, rows, _ = parse_feed(raw, URL)
        self.assertEqual(title, 'Literal <title>')
        self.assertEqual(rows[0]['title'], '<b>literal</b>')
        self.assertEqual(rows[0]['body'], 'literal <b>x</b> & entity')
        self.assertEqual(rows[0]['key'], hashlib.sha256(b'literal\n').hexdigest())

    def test_atom_xhtml_depth_and_summary_fallback(self):
        prefix = b'<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom</title><entry><id>1</id><title>Title</title>'
        suffix = b'</entry></feed>'
        body = b'<content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">' + b'<span>'*2500 + b'x' + b'</span>'*2500 + b'</div></content>'
        self.assertEqual(parse_feed(prefix+body+suffix, URL)[1][0]['body'], 'x')
        self.assertEqual(parse_feed(prefix+b'<content type="xhtml"/><summary>Fallback</summary>'+suffix, URL)[1][0]['body'], 'Fallback')
        self.assertEqual(len(parse_feed(prefix+b'<summary>'+b'a'*9000+b'</summary>'+suffix, URL)[1][0]['body']), 8192)
