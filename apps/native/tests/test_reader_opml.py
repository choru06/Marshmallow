import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.reader_core import ReaderStore, parse_feed
from apps.native.reader_opml import parse_opml, load_opml, import_subscriptions, encode_opml, save_opml
from test_reader import RSS, URL


class OpmlTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = ReaderStore(self.root / 'private/feeds.sqlite3')
        self.addCleanup(self.store.close)

    def test_nested_import_preserves_flags_and_skips_duplicates(self):
        title, items, _ = parse_feed(RSS, URL)
        self.store.merge(URL, title, items)
        article = self.store.articles()[0]['id']
        self.store.flag(article, 'starred', True)
        self.store.flag(article, 'unread', False)
        raw = b'<opml version="2.0"><body><outline text="group"><outline xmlUrl="https://example.org/feed" title="changed"/><outline xmlUrl="https://example.com/rss" text="Other"/><outline xmlUrl="https://example.com/rss"/></outline></body></opml>'
        self.assertEqual(import_subscriptions(self.store, parse_opml(raw)), 1)
        self.assertEqual(self.store.detail(article)['starred'], 1)
        self.assertEqual(self.store.detail(article)['unread'], 0)
        self.assertEqual({r['title'] for r in self.store.feeds()}, {'Example', 'Other'})
        self.assertEqual(len(self.store.articles()), 1)

    def test_limit_is_atomic(self):
        with patch('apps.native.reader_opml.MAX_FEEDS', 1):
            with self.assertRaisesRegex(ValueError, 'feed-limit'):
                import_subscriptions(self.store, [('https://example.org/a', 'A'), ('https://example.org/b', 'B')])
        self.assertEqual(self.store.feeds(), [])

    def test_reject_unsafe_or_unsupported_xml(self):
        for data in (b'<!DOCTYPE opml><opml><body/></opml>', b'<opml><body><outline xmlUrl="http://example.org"/></body></opml>', b'<opml><body/></opml>', b'x'*262145):
            with self.assertRaises(ValueError):
                parse_opml(data)

    def test_export_round_trip_no_overwrite_and_no_links(self):
        rows = [('https://example.org/a?x=1&y=2', '한글 & A')]
        import_subscriptions(self.store, rows)
        data = encode_opml(self.store.feeds())
        path = self.root / 'backup.opml'
        self.assertTrue(save_opml(path, data))
        self.assertEqual(load_opml(path), rows)
        with self.assertRaises(FileExistsError):
            save_opml(path, b'other')
        self.assertEqual(path.read_bytes(), data)
        link = self.root / 'link.opml'
        link.symlink_to(path)
        with self.assertRaises(OSError):
            load_opml(link)
        with self.assertRaises(FileExistsError):
            save_opml(link, data)
        self.assertFalse(list(self.root.glob('.mallow-opml-*')))
