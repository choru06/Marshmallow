"""Real Qt signals, queued worker delivery, and two committed reader feeds."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
from pathlib import Path
import tempfile
import unittest

try:
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
except ModuleNotFoundError as error:
    if error.name != 'PySide6':
        raise
    raise unittest.SkipTest('Reader signal test requires Qt') from error

from apps.native.host import make_host, dispose_native_host
from apps.native.reader_core import parse_feed


class ReaderQtHandoffTests(unittest.TestCase):
    def test_data_observers_cannot_overtake_the_idle_notification(self):
        app = QGuiApplication.instance() or QGuiApplication([])
        a, b = 'https://example.org/a', 'https://example.org/b'
        calls = []
        raw = b'<rss><channel><title>Fixture</title><item><guid>1</guid><title>Article</title></item></channel></rss>'

        def fixture(url):
            calls.append(url)
            return parse_feed(raw, url)

        with tempfile.TemporaryDirectory() as tmp:
            host = make_host('reader', reader_path=Path(tmp) / 'private/reader.sqlite3',
                             reader_fetcher=fixture, reduced_motion=True)
            try:
                attempted, fetched, idle = [], [], []
                def changed():
                    attempted.append(('changed', host.readerBusy, host.subscribeReader(b)))
                def selected(feed):
                    fetched.append(feed)
                    attempted.append(('fetched', host.readerBusy, host.subscribeReader(b)))
                def state():
                    if not host.readerBusy:
                        idle.append((len(fetched), host.readerStatus))
                        if len(idle) == 1:
                            attempted.append(('idle', False, host.subscribeReader(b)))
                host.readerChanged.connect(changed)
                host.readerFetched.connect(selected)
                host.readerStateChanged.connect(state)
                self.assertTrue(host.subscribeReader(a))
                for _ in range(150):
                    if len(idle) >= 2 and not host.readerBusy:
                        break
                    QTest.qWait(20)
                self.assertFalse(host.readerBusy)
                self.assertEqual(calls, [a, b])
                self.assertEqual(attempted, [
                    ('changed', True, False), ('fetched', True, False), ('idle', False, True),
                    ('changed', True, False), ('fetched', True, False)])
                self.assertEqual([n for n, _ in idle], [1, 2])
                self.assertTrue(all('1개 기사 확인' in status for _, status in idle))
                self.assertEqual(len(set(fetched)), 2)
                self.assertEqual({row['id'] for row in host.readerFeeds}, set(fetched))
                self.assertEqual(host.readerPage('', 'all', '', False, False, 0)['total'], 2)
            finally:
                dispose_native_host(host)

    def test_refresh_keeps_filtered_page_and_focused_article(self):
        from apps.native.host import create_engine
        from PySide6.QtQuickControls2 import QQuickStyle
        QQuickStyle.setStyle('Basic')
        app = QGuiApplication.instance() or QGuiApplication([])
        feed_url = 'https://example.org/feed'
        raw = ('<rss><channel><title>Fixture</title>' + ''.join(
            f'<item><guid>{i}</guid><title>Article {i}</title></item>' for i in range(125)
        ) + '</channel></rss>').encode()
        calls = []

        def fixture(url):
            calls.append(url)
            return parse_feed(raw, url)

        with tempfile.TemporaryDirectory() as tmp:
            host = make_host('reader', reader_path=Path(tmp) / 'private/reader.sqlite3',
                             reader_fetcher=fixture, reduced_motion=True)
            engine = None
            try:
                engine, url = create_engine('reader', host)
                engine.load(url)
                self.assertTrue(engine.rootObjects())
                window = engine.rootObjects()[0]
                window.resize(1060, 760)
                window.show()

                def settle():
                    for _ in range(200):
                        if not host.readerBusy:
                            break
                        QTest.qWait(20)
                    self.assertFalse(host.readerBusy, host.readerStatus)
                    QTest.qWait(200)

                self.assertTrue(host.subscribeReader(feed_url))
                settle()
                feed = host.readerFeeds[0]['id']
                self.assertEqual(window.property('feed'), feed)
                pending = [window.contentItem()]
                search = None
                while pending:
                    item = pending.pop()
                    if item.objectName() == 'readerSearch':
                        search = item
                        break
                    pending.extend(item.childItems())
                self.assertIsNotNone(search)
                search.setProperty('text', 'Article')
                window.setProperty('mode', 'unread')
                QTest.qWait(200)
                self.assertTrue(window.refresh(0, 100))
                page = host.readerPage(feed, 'unread', 'Article', False, False, 100)
                self.assertTrue(page['ok'])
                article = page['rows'][0]['id']
                window.select(article)
                window.setProperty('focusReading', True)
                self.assertTrue(host.refreshReader(feed))
                settle()
                self.assertEqual(calls, [feed_url, feed_url])
                self.assertEqual(search.property('text'), 'Article')
                self.assertEqual(window.property('mode'), 'unread')
                self.assertEqual(window.property('pageOffset'), 100)
                self.assertEqual(window.property('selectedId'), article)
                self.assertTrue(window.property('focusReading'))
            finally:
                dispose_native_host(host, engine)
