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
