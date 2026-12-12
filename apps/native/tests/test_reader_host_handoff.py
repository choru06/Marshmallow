"""Reader fetch publication owns its lane until all synchronous observers return."""
from concurrent.futures import Future
import sqlite3
import unittest
from unittest.mock import Mock, patch

try:
    from apps.native.reader_host import ReaderHost
except ModuleNotFoundError as error:
    if error.name != 'PySide6':
        raise
    raise unittest.SkipTest('Reader host requires Qt') from error


A = 'https://example.org/a'
B = 'https://example.org/b'


def finished():
    future = Future()
    future.set_result(('Fixture', [{'title': 'Article'}], True))
    return future


class Harness:
    def __init__(self):
        self._store = Mock()
        self._store.feeds.return_value = [dict(id='a', title='A', url=A), dict(id='b', title='B', url=B)]
        self._store.feed_snapshot.return_value = [dict(id='a', title='A', unread=1),
                                                   dict(id='b', title='B', unread=0)]
        self._store.merge.return_value = 'a'
        self._feeds = []
        self._future = self._job = self._batch = None
        self._batch_done = self._batch_failed = self._batch_total = self._batch_truncated = 0
        self._batch_readback_failed = 0
        self._batch_cancelled = False
        self._status = ''
        self._local_readback_failed = False
        self._pool = Mock()
        self._pool.submit.side_effect = lambda *_: finished()
        self._completion = Mock()
        self._fetcher = Mock()
        self.readerChanged = Mock()
        self.readerStateChanged = Mock()
        self.readerFetched = Mock()

    @property
    def readerBusy(self):
        return self._future is not None or self._batch is not None


for name in ('_message', '_reload', '_start', 'subscribeReader', 'refreshReader',
             'refreshAllReader', '_next_batch', 'stopReaderBatch', '_finish', 'close_reader'):
    setattr(Harness, name, getattr(ReaderHost, name))


class ReaderHostHandoffTests(unittest.TestCase):
    def test_start_watches_before_synchronous_state_publication(self):
        host = Harness()
        host.readerStateChanged.emit.side_effect = lambda: host._completion.watch.assert_called_once_with(host._future)
        self.assertTrue(host.subscribeReader(A))
        self.assertTrue(host.readerBusy)

    def test_completion_keeps_lane_through_data_and_selection_publication(self):
        host = Harness()
        self.assertTrue(host.subscribeReader(A))
        attempted = []
        host.readerChanged.emit.side_effect = lambda: attempted.append(host.subscribeReader(B))
        host.readerFetched.emit.side_effect = lambda _feed: attempted.append(host.subscribeReader(B))
        # Start the next job only from the idle notification, after both old data signals.
        def on_state():
            if not host.readerBusy:
                self.assertEqual(attempted, [False, False])
                self.assertTrue(host.subscribeReader(B))
        host.readerStateChanged.emit.side_effect = on_state
        host._finish()
        self.assertEqual(attempted, [False, False])
        self.assertTrue(host.readerBusy)
        self.assertEqual(host._job, (B, False))
        self.assertEqual(host._status, '피드를 가져오는 중…')
        host.readerFetched.emit.assert_called_once_with('a')
        self.assertEqual(host._pool.submit.call_count, 2)

    def test_existing_feed_refresh_publishes_data_without_requesting_navigation(self):
        host = Harness()
        self.assertTrue(host.refreshReader('a'))
        host._finish()
        host._store.merge.assert_called_once_with(A, 'Fixture', [{'title': 'Article'}], existing=True)
        host.readerChanged.emit.assert_called_once_with()
        host.readerFetched.emit.assert_not_called()
        self.assertFalse(host.readerBusy)
        self.assertIn('1개 기사 확인', host._status)

    def test_close_from_data_observer_retires_single_and_batch_completion(self):
        for batch in (False, True):
            with self.subTest(batch=batch):
                host = Harness()
                self.assertTrue(host.refreshAllReader() if batch else host.subscribeReader(A))
                status = host._status
                host.readerChanged.emit.side_effect = host.close_reader
                host.readerStateChanged.reset_mock()
                host._finish()
                self.assertFalse(host.readerBusy)
                self.assertIsNone(host._store)
                self.assertEqual(host._status, status)
                host.readerStateChanged.emit.assert_not_called()
                host.readerFetched.emit.assert_not_called()
                host._pool.submit.assert_called_once()
                self.assertEqual(host._batch_done, 0)

    def test_close_from_selection_observer_has_no_late_idle_message(self):
        host = Harness()
        host.subscribeReader(A)
        host.readerFetched.emit.side_effect = lambda _feed: host.close_reader()
        status = host._status
        host.readerStateChanged.reset_mock()
        host._finish()
        self.assertIsNone(host._store)
        self.assertEqual(host._status, status)
        host.readerStateChanged.emit.assert_not_called()

    def test_submission_failure_leaves_no_job_and_batch_can_advance(self):
        host = Harness()
        first = host._pool
        second, third = Mock(), Mock()
        first.submit.side_effect = RuntimeError('fixture submit failed')
        second.submit.side_effect = RuntimeError('fixture submit failed')
        third.submit.return_value = finished()
        with patch('apps.native.reader_host.ThreadPoolExecutor', side_effect=[second, third]):
            self.assertFalse(host.subscribeReader(A))
            self.assertIsNone(host._job)
            self.assertFalse(host.readerBusy)
            self.assertIs(host._pool, second)
            first.shutdown.assert_called_once_with(wait=False, cancel_futures=True)
            host._completion.watch.assert_not_called()
            self.assertIn('시작하지 못했습니다', host._status)
            self.assertTrue(host.refreshAllReader())
        self.assertIs(host._pool, third)
        second.shutdown.assert_called_once_with(wait=False, cancel_futures=True)
        self.assertEqual(host._job, (B, True))
        self.assertEqual(host._batch_done, 1)
        self.assertEqual(host._batch_failed, 1)
        host._finish()
        self.assertFalse(host.readerBusy)
        self.assertIn('성공 1 · 실패 1 · 미실행 0', host._status)

    def test_stop_during_batch_publication_preserves_current_success(self):
        host = Harness()
        host.refreshAllReader()
        host.readerChanged.emit.side_effect = host.stopReaderBatch
        host._finish()
        self.assertFalse(host.readerBusy)
        host._pool.submit.assert_called_once()
        self.assertIn('중단 · 성공 1 · 실패 0 · 미실행 1', host._status)
        self.assertIn('기사 한도 도달 1개 피드', host._status)

    def test_close_during_failed_batch_start_does_not_publish_old_summary(self):
        host = Harness()
        retired, replacement = host._pool, Mock()
        retired.submit.side_effect = RuntimeError('fixture submit failed')
        host.readerStateChanged.emit.side_effect = host.close_reader
        with patch('apps.native.reader_host.ThreadPoolExecutor', return_value=replacement):
            self.assertTrue(host.refreshAllReader())
        self.assertIsNone(host._store)
        self.assertEqual(host._batch_done, 0)
        self.assertEqual(host._batch_failed, 0)
        self.assertIn('시작하지 못했습니다', host._status)
        host.readerStateChanged.emit.assert_called_once()
        retired.submit.assert_called_once()
        retired.shutdown.assert_called_once_with(wait=False, cancel_futures=True)
        replacement.submit.assert_not_called()
        replacement.shutdown.assert_called_once_with(wait=True, cancel_futures=True)

    def test_committed_merge_and_readback_failure_are_distinct(self):
        for batch in (False, True):
            with self.subTest(batch=batch):
                host = Harness()
                if batch:
                    host._store.feeds.return_value = host._store.feeds.return_value[:1]
                self.assertTrue(host.refreshAllReader() if batch else host.subscribeReader(A))
                host._store.feed_snapshot.side_effect = sqlite3.OperationalError('fixture readback failure')
                host._finish()
                self.assertFalse(host.readerBusy)
                host._store.merge.assert_called_once()
                host.readerFetched.emit.assert_not_called()
                host.readerChanged.emit.assert_not_called()
                self.assertIn('목록을 다시 읽지 못했습니다' if not batch else '목록 읽기 실패 1개 피드', host._status)
                if batch:
                    self.assertIn('성공 1 · 실패 0', host._status)
                else:
                    self.assertIn('피드를 저장했지만', host._status)
