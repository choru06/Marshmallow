"""A committed fetch can recover its feed snapshot without another fetch or merge."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

try:
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QSignalSpy, QTest
except ModuleNotFoundError as error:
    if error.name != 'PySide6':
        raise
    raise unittest.SkipTest('Reader fetch readback requires Qt') from error

from apps.native.host import make_host, dispose_native_host
from apps.native.reader_core import parse_feed


URL = 'https://example.org/feed'
RSS = b'<rss><channel><title>Fixture</title><item><guid>1</guid><title>Article</title></item></channel></rss>'


class ReaderFetchReadbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def check_readback_recovery(self, batch):
        with tempfile.TemporaryDirectory() as tmp:
            fetcher = Mock(side_effect=lambda url: parse_feed(RSS, url))
            host = make_host('reader', reader_path=Path(tmp) / 'private/reader.sqlite3',
                             reader_fetcher=fetcher, reduced_motion=True)
            try:
                self.assertTrue(host.readerAvailable, host.readerStatus)
                self.assertFalse(host.readerRefreshRequired)
                if batch:
                    host._store.merge(URL, 'Fixture', [])
                    self.assertTrue(host.reloadReader())
                previous = host.readerFeeds
                changed = QSignalSpy(host.readerChanged)
                fetched = QSignalSpy(host.readerFetched)
                state = QSignalSpy(host.readerStateChanged)
                with patch.object(host._store, 'merge', wraps=host._store.merge) as merge, \
                        patch.object(host._store, 'feed_snapshot',
                                     wraps=host._store.feed_snapshot,
                                     side_effect=sqlite3.OperationalError('fixture readback failure')) as snapshot:
                    self.assertTrue(host.refreshAllReader() if batch else host.subscribeReader(URL))
                    for _ in range(150):
                        if not host.readerBusy:
                            break
                        QTest.qWait(20)
                    self.assertFalse(host.readerBusy)
                    # The article really committed even though publication failed.
                    self.assertEqual(host.readerPage('', 'all', '', False, False, 0)['total'], 1)
                    self.assertEqual(host.readerFeeds, previous)
                    self.assertEqual(changed.count(), 0)
                    self.assertEqual(fetched.count(), 0)
                    fetcher.assert_called_once_with(URL)
                    merge.assert_called_once()
                    self.assertTrue(host.readerRefreshRequired)
                    if batch:
                        self.assertIn('성공 1 · 실패 0', host.readerStatus)
                        self.assertIn('목록 읽기 실패 1개 피드', host.readerStatus)

                    self.assertFalse(host.reloadReader())
                    self.assertTrue(host.readerRefreshRequired)
                    snapshot.side_effect = None
                    before = state.count()
                    self.assertTrue(host.reloadReader())
                    self.assertFalse(host.readerRefreshRequired)
                    self.assertEqual(host.readerFeeds, [dict(id=host._store.feeds()[0]['id'],
                                                           title='Fixture', unread=1)])
                    self.assertEqual(changed.count(), 1)
                    self.assertGreater(state.count(), before)
                    self.assertEqual(fetched.count(), 0)
                    fetcher.assert_called_once_with(URL)
                    merge.assert_called_once()
            finally:
                dispose_native_host(host)

    def test_single_committed_fetch_readback_failure_retries_only_snapshot(self):
        self.check_readback_recovery(False)

    def test_batch_committed_fetch_readback_failure_retries_only_snapshot(self):
        self.check_readback_recovery(True)
