import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.reader_core import ReaderStore, parse_feed
from apps.native.reader_opml import parse_opml, load_opml, import_subscriptions, encode_opml, save_opml
from apps.native.tests.test_reader import RSS, URL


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

    def test_opml_round_trip_preserves_literal_labels(self):
        labels = ('A <B> C', 'A &amp; B', '<script>literal</script>',
                  '한글 😀', 'line\nnext', 'a  b', 'a\tb', '  A  ', 'x'*256)
        rows = [(f'https://example.org/{i}', label) for i, label in enumerate(labels)]
        import_subscriptions(self.store, rows)
        restored = parse_opml(encode_opml(self.store.feeds()))
        self.assertEqual(dict(restored), dict(rows))

    def test_opml_blank_title_fallback_and_length_limit(self):
        raw = b'<opml><body><outline title=" " text="Other" xmlUrl="https://example.org/feed"/></body></opml>'
        self.assertEqual(parse_opml(raw), [('https://example.org/feed', 'Other')])
        url = 'https://example.org/feed'
        for title, expected in (('x'*257, 'x'*256), (' ', url)):
            self.assertEqual(parse_opml(encode_opml([dict(url=url, title=title)])), [(url, expected)])

    def test_reader_opml_label_is_plain_in_selector_and_popup(self):
        try:
            from PySide6.QtCore import QUrl, Qt
            from PySide6.QtQml import QQmlExpression, qmlContext
        except ImportError:
            self.skipTest('PySide6 is required for the Reader OPML UI contract')
        from PySide6.QtTest import QTest
        from apps.native.tests.test_qml import QmlTests
        QmlTests.setUpClass()
        ui = QmlTests(methodName='runTest')
        self.addCleanup(ui.doCleanups)
        from apps.native.reader_opml import encode_opml
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            title = '<b>literal</b> &amp; <img src="https://example.org/image.png">'
            opml = path / "feeds.opml"
            opml.write_bytes(encode_opml([dict(url="https://example.org/feed", title=title)]))
            ui.load("reader", reader_path=path/"private/feeds.sqlite3")
            ui.window.resize(1060, 760)
            self.assertTrue(ui.host.importReaderOpml(QUrl.fromLocalFile(str(opml))))
            QTest.qWait(80)
            ui.click("readerFeedSelector")
            option = ui.item("readerFeedOptionLabel1")
            self.assertEqual(option.property("text"), title + " · 0")
            self.assertEqual(QQmlExpression(qmlContext(option), option, "textFormat === Text.PlainText").evaluate(), (True, False))
            # Select the second item through the existing keyboard contract.
            QTest.keyClick(ui.window, Qt.Key.Key_Down)
            QTest.keyClick(ui.window, Qt.Key.Key_Return)
            QTest.qWait(80)
            label = ui.item("readerFeedLabel")
            self.assertEqual(label.property("text"), title + " · 0")
            self.assertEqual(QQmlExpression(qmlContext(label), label, "textFormat === Text.PlainText").evaluate(), (True, False))
            self.assertFalse(ui.warnings, ui.warnings)


    def test_export_parent_replacement_and_sync_failure(self):
        parent = self.root / 'destination'
        parent.mkdir()
        moved = self.root / 'moved'
        path = parent / 'feeds.opml'
        data = b'<opml><body/></opml>'
        sync = os.fsync

        def replace(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                parent.rename(moved)
                parent.mkdir()
                path.write_bytes(b'keep')

        with patch('os.fsync', side_effect=replace), self.assertRaises(OSError):
            save_opml(path, data)
        self.assertEqual(path.read_bytes(), b'keep')
        self.assertEqual(list(moved.iterdir()), [])
        path.unlink()

        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError('sync failed')
            sync(fd)

        with patch('os.fsync', side_effect=fail_directory):
            self.assertFalse(save_opml(path, data))
        self.assertEqual(path.read_bytes(), data)
        self.assertFalse(list(parent.glob('.mallow-opml-*')))

    def test_export_reports_replaced_published_name(self):
        path = self.root / 'feeds.opml'
        sync = os.fsync

        def replace_published(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                path.unlink()
                path.write_bytes(b'replacement')
            sync(fd)

        with patch('os.fsync', side_effect=replace_published):
            self.assertFalse(save_opml(path, b'<opml><body/></opml>'))
        self.assertEqual(path.read_bytes(), b'replacement')
        self.assertFalse(list(self.root.glob('.mallow-opml-*')))

    def test_export_never_unlinks_replacement_staging_name(self):
        path = self.root / 'feeds.opml'
        data = b'<opml><body/></opml>'
        for phase in ('before-link', 'after-link'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory(dir=self.root) as tmp:
                root = Path(tmp)
                path = root / 'feeds.opml'
                sync, link = os.fsync, os.link
                replaced = []

                def replace_staging():
                    staging = next(root.glob('.mallow-opml-*'))
                    staging.rename(root / 'retired')
                    staging.write_bytes(b'keep foreign file')
                    replaced.append(staging)

                def after_sync(fd):
                    if phase == 'before-link' and stat.S_ISREG(os.fstat(fd).st_mode):
                        replace_staging()
                    sync(fd)

                def after_link(*args, **kwargs):
                    link(*args, **kwargs)
                    if phase == 'after-link':
                        replace_staging()

                with patch('os.fsync', side_effect=after_sync), patch('os.link', side_effect=after_link):
                    if phase == 'before-link':
                        with self.assertRaises(OSError):
                            save_opml(path, data)
                        self.assertFalse(path.exists())
                    else:
                        self.assertFalse(save_opml(path, data))
                        self.assertEqual(path.read_bytes(), data)
                self.assertEqual(len(replaced), 1)
                self.assertEqual(replaced[0].read_bytes(), b'keep foreign file')

    def test_export_rejects_symlink_parent(self):
        alias = self.root / 'alias'
        target = self.root / 'target'
        target.mkdir()
        alias.symlink_to(target, target_is_directory=True)
        with self.assertRaises(OSError):
            save_opml(alias / 'feeds.opml', b'example')
        self.assertEqual(list(target.iterdir()), [])

    def test_long_fallback_labels_are_bounded_and_stable_across_backups(self):
        import xml.etree.ElementTree as ET
        url = 'https://example.org/' + 'a' * 1000
        for title, text, expected in (
                ('', '', url[:256]), (' ' * 256 + 'x', 'other', 'other'),
                ('한글 😀 & <tag>\n\t', '', '한글 😀 & <tag>\n\t'),
                ('x' * 257, '', 'x' * 256)):
            with self.subTest(title=title[:20]):
                root = ET.Element('opml')
                body = ET.SubElement(root, 'body')
                ET.SubElement(body, 'outline', title=title, text=text, xmlUrl=url)
                parsed = parse_opml(ET.tostring(root))
                self.assertEqual(parsed, [(url, expected)])
                exported = encode_opml([dict(url=u, title=t) for u, t in parsed])
                self.assertEqual(parse_opml(exported), parsed)
        # Existing imports with unbounded fallback titles can still export
        # a valid backup without changing the stored URL or title.
        import_subscriptions(self.store, [(url, url)])
        self.assertEqual(parse_opml(encode_opml(self.store.feeds())), [(url, url[:256])])
        self.assertEqual(self.store.feeds()[0]['title'], url)

    def test_export_rejects_xml_forbidden_label_characters(self):
        for char in ('\0', '\x0b', '\ufffe', '\ud800'):
            with self.subTest(char=repr(char)), self.assertRaisesRegex(ValueError, 'invalid-label'):
                encode_opml([dict(url='https://example.org/feed', title='a' + char)])
