"""A failed executor submission must never send a later network request."""
from concurrent.futures import CancelledError, ThreadPoolExecutor
from threading import Thread, Event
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


class Harness:
    def __init__(self):
        self._store = Mock()
        self._store.feeds.return_value = [dict(id='a', title='A', url=A),
                                          dict(id='b', title='B', url=B)]
        self._store.feed_snapshot.return_value = []
        self._store.merge.return_value = 'b'
        self._feeds = []
        self._future = self._job = self._batch = None
        self._batch_done = self._batch_failed = self._batch_total = self._batch_truncated = 0
        self._batch_readback_failed = 0
        self._batch_cancelled = False
        self._status = ''
        self._local_readback_failed = False
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='reader-fixture')
        self._completion = Mock()
        self.calls = []
        self._fetcher = self.fetch
        self.readerChanged = Mock()
        self.readerStateChanged = Mock()
        self.readerFetched = Mock()

    def fetch(self, url):
        self.calls.append(url)
        return ('Fixture', [], False)

    @property
    def readerBusy(self):
        return self._future is not None or self._batch is not None


for name in ('_message', '_reload', '_start', 'subscribeReader', 'refreshReader',
             'refreshAllReader', '_next_batch', 'stopReaderBatch', '_finish', 'close_reader'):
    setattr(Harness, name, getattr(ReaderHost, name))


class ReaderSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.host = Harness()
        self.addCleanup(self.host.close_reader)

    def test_thread_start_failure_does_not_fetch_old_url_on_retry(self):
        host = self.host
        retired = host._pool
        with patch.object(Thread, 'start', side_effect=RuntimeError('fixture thread start')):
            self.assertFalse(host.subscribeReader(A))
        self.assertFalse(host.readerBusy)
        self.assertTrue(host.subscribeReader(B))
        host._future.result(timeout=3)
        host._finish()
        self.assertEqual(host.calls, [B])
        self.assertIsNot(host._pool, retired)
        self.assertFalse(host.readerBusy)
        host._store.merge.assert_called_once_with(B, 'Fixture', [], existing=False)

    def test_batch_failure_counts_old_feed_without_late_network_request(self):
        host = self.host
        real_start = Thread.start
        attempts = 0

        def fail_first(thread):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise OSError('fixture thread start')
            return real_start(thread)

        with patch.object(Thread, 'start', fail_first):
            self.assertTrue(host.refreshAllReader())
            host._future.result(timeout=3)
        host._finish()
        self.assertEqual(host.calls, [B])
        self.assertFalse(host.readerBusy)
        self.assertIn('성공 1 · 실패 1 · 미실행 0', host._status)
        host._store.merge.assert_called_once_with(B, 'Fixture', [], existing=True)

    def test_worker_started_before_submission_error_is_never_admitted(self):
        host = self.host
        actual = host._pool
        entered = Event()

        class StartsThenRejects:
            future = None

            def submit(self, fn, *args):
                def run():
                    entered.set()
                    return fn(*args)
                self.future = actual.submit(run)
                if not entered.wait(3):
                    raise RuntimeError('fixture worker did not start')
                raise OSError('fixture late submit failure')

            def shutdown(self, **kwargs):
                actual.shutdown(**kwargs)

        retired = StartsThenRejects()
        host._pool = retired
        self.assertFalse(host.subscribeReader(A))
        self.assertIsNotNone(retired.future)
        with self.assertRaises((RuntimeError, CancelledError)):
            retired.future.result(timeout=3)
        self.assertEqual(host.calls, [])
        self.assertTrue(host.subscribeReader(B))
        host._future.result(timeout=3)
        host._finish()
        self.assertEqual(host.calls, [B])

    def test_failure_observer_can_retry_using_only_new_executor(self):
        host = self.host
        real_start = Thread.start
        attempts = 0
        retried = []

        def fail_first(thread):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError('fixture start failure')
            return real_start(thread)

        def state():
            if not host.readerBusy and not retried:
                retried.append(host.subscribeReader(B))

        host.readerStateChanged.emit.side_effect = state
        with patch.object(Thread, 'start', fail_first):
            self.assertFalse(host.subscribeReader(A))
            self.assertEqual(retried, [True])
            host._future.result(timeout=3)
        host._finish()
        self.assertEqual(host.calls, [B])
