"""Local writes must not be reported as failed when only readback fails."""
import sqlite3
import unittest
from unittest.mock import Mock, patch

try:
    from apps.native import reader_host
except ModuleNotFoundError as error:
    if error.name != 'PySide6':
        raise
    reader_host = None


class HostHarness:
    def __init__(self):
        self._store = Mock()
        self._store.unread_counts.return_value = {'new': 1}
        self._store.feeds.return_value = [{'id': 'new', 'title': 'New'}]
        self._store.mark_read_batch.return_value = 2
        self._feeds = [{'id': 'old', 'title': 'Old', 'unread': 2}]
        self._status = ''
        self._local_readback_failed = False
        self.readerBusy = False
        self.readerChanged = Mock()
        self.readerStateChanged = Mock()
        self._local_opml = Mock(return_value='/fixture.opml')


if reader_host is not None:
    for name in ('_message', '_reload', 'reloadReader', '_publish_local_write',
                 'markReaderBatch', 'flagReader', 'removeReaderFeed', 'importReaderOpml'):
        if hasattr(reader_host.ReaderHost, name):
            setattr(HostHarness, name, getattr(reader_host.ReaderHost, name))


@unittest.skipIf(reader_host is None, 'requires PySide6')
class ReaderLocalWriteTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(reader_host, 'load_opml', side_effect=lambda path: path))
        self.enterContext(patch.object(reader_host, 'import_subscriptions',
                                       side_effect=lambda store, rows: store.import_subscriptions(rows)))

    def test_committed_writes_survive_readback_failure_and_retry_only_reads(self):
        for method, args, write, expected in (
            ('markReaderBatch', (['a', 'b'],), 'mark_read_batch', '2개 기사'),
            ('flagReader', ('a', 'starred', True), 'flag', '기사 상태를 저장했습니다'),
            ('removeReaderFeed', ('old',), 'remove', '제거했습니다'),
            ('importReaderOpml', (object(),), 'import_subscriptions', '구독 3개 추가'),
        ):
            with self.subTest(method=method):
                host = HostHarness()
                host._store.import_subscriptions.return_value = 3
                host._store.feeds.side_effect = sqlite3.OperationalError('readback')
                self.assertTrue(getattr(host, method)(*args))
                self.assertTrue(host._local_readback_failed)
                self.assertIn(expected, host._status)
                self.assertIn('다시 읽지 못했습니다', host._status)
                self.assertEqual(host._feeds[0]['id'], 'old')
                host.readerChanged.emit.assert_not_called()
                getattr(host._store, write).assert_called_once()
                self.assertFalse(host.reloadReader())
                self.assertTrue(host._local_readback_failed)
                host._store.feeds.side_effect = None
                self.assertTrue(host.reloadReader())
                self.assertFalse(host._local_readback_failed)
                self.assertEqual(host._feeds, [{'id': 'new', 'title': 'New', 'unread': 1}])
                self.assertIn('다시 읽었습니다', host._status)
                getattr(host._store, write).assert_called_once()

    def test_failed_write_never_claims_commit(self):
        host = HostHarness()
        host._store.remove.side_effect = sqlite3.OperationalError('write failed')
        self.assertFalse(host.removeReaderFeed('old'))
        self.assertFalse(host._local_readback_failed)
        self.assertIn('제거하지 못했습니다', host._status)
        host._store.feeds.assert_not_called()

    def test_reentrant_new_work_owns_status(self):
        host = HostHarness()
        def start_new():
            host.readerBusy = True
            host._message('new worker')
        host.readerChanged.emit.side_effect = start_new
        self.assertTrue(host.removeReaderFeed('old'))
        self.assertEqual(host._status, 'new worker')

    def test_busy_reading_flag_preserves_worker_status(self):
        host = HostHarness()
        host.readerBusy = True
        host._status = 'network worker'
        self.assertTrue(host.flagReader('a', 'starred', True))
        self.assertEqual(host._status, 'network worker')
        host._store.unread_counts.side_effect = OSError('readback')
        self.assertTrue(host.flagReader('a', 'starred', False))
        self.assertTrue(host._local_readback_failed)
        self.assertIn('기사 상태를 저장했습니다', host._status)
