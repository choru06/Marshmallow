"""A rejected single-worker submission must never be replayed later."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

from apps.native.worker_submission import WorkerStartError, submit_lane


class WorkerSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='files-test')
        self.addCleanup(lambda: self.pool.shutdown(wait=True, cancel_futures=True))

    def submit(self, work, *args, **kwargs):
        self.pool, future = submit_lane(self.pool, 'files-test', work, *args, **kwargs)
        return future

    def test_rejected_write_never_runs_after_recovery(self):
        old_pool = self.pool
        with TemporaryDirectory() as directory:
            old_path = Path(directory) / 'rejected'
            new_path = Path(directory) / 'accepted'
            with patch.object(Thread, 'start', side_effect=RuntimeError('no thread')):
                failed = self.submit(old_path.write_text, 'old')
            self.assertTrue(failed.done())
            with self.assertRaises(WorkerStartError):
                failed.result()
            self.assertIsNot(old_pool, self.pool)
            with self.assertRaises(RuntimeError):
                old_pool.submit(lambda: None)
            self.submit(new_path.write_text, 'new').result(timeout=5)
            self.assertFalse(old_path.exists())
            self.assertEqual(new_path.read_text(), 'new')

    def test_repeated_failures_are_independent_and_recover(self):
        work = Mock(return_value=42)
        retired = []
        with patch.object(Thread, 'start', side_effect=OSError('no resources')) as start:
            for _ in range(8):
                retired.append(self.pool)
                self.assertIsInstance(self.submit(work).exception(), WorkerStartError)
        self.assertEqual(start.call_count, 8)
        work.assert_not_called()
        for pool in retired:
            with self.assertRaises(RuntimeError):
                pool.submit(lambda: None)
        self.assertEqual(self.submit(work).result(timeout=5), 42)
        work.assert_called_once_with()

    def test_success_and_worker_error_keep_existing_pool(self):
        pool = self.pool
        self.assertEqual(self.submit(lambda x, *, scale: x * scale, 7, scale=3).result(timeout=5), 21)
        error = ValueError('real worker failure')
        self.assertIs(self.submit(Mock(side_effect=error)).exception(timeout=5), error)
        self.assertIs(self.pool, pool)

    def test_unexpected_submit_error_propagates(self):
        pool = self.pool
        with patch.object(pool, 'submit', side_effect=TypeError('bad call')):
            with self.assertRaisesRegex(TypeError, 'bad call'):
                self.submit(lambda: None)
        self.assertIs(pool, self.pool)
        self.assertEqual(self.submit(lambda: 1).result(timeout=5), 1)

    def test_started_worker_cannot_mutate_before_submit_acceptance(self):
        original = self.pool
        entered = Event()
        inner = None
        submit = original.submit

        def reject_after_start(fn, *args, **kwargs):
            nonlocal inner
            def run():
                entered.set()
                return fn(*args, **kwargs)
            inner = submit(run)
            self.assertTrue(entered.wait(3))
            raise OSError('injected late rejection')

        with TemporaryDirectory() as directory:
            rejected = Path(directory) / 'rejected'
            accepted = Path(directory) / 'accepted'
            with patch.object(original, 'submit', side_effect=reject_after_start):
                failed = self.submit(rejected.write_text, 'rejected')
            self.assertIsInstance(failed.exception(), WorkerStartError)
            self.assertIsNot(self.pool, original)
            try:
                inner_error = inner.exception(timeout=3)
                self.assertFalse(rejected.exists())
                self.assertIsInstance(inner_error, WorkerStartError)
                self.submit(accepted.write_text, 'accepted').result(timeout=3)
                self.assertEqual(accepted.read_text(), 'accepted')
            finally:
                original.shutdown(wait=True, cancel_futures=True)

    def test_unexpected_late_exception_rejects_work_without_stuck_gate(self):
        pool = self.pool
        entered = Event()
        inner = None
        submit = pool.submit

        def reject_after_start(fn, *args, **kwargs):
            nonlocal inner
            def run():
                entered.set()
                return fn(*args, **kwargs)
            inner = submit(run)
            self.assertTrue(entered.wait(3))
            raise TypeError('injected unexpected rejection')

        work = Mock()
        with patch.object(pool, 'submit', side_effect=reject_after_start):
            with self.assertRaisesRegex(TypeError, 'injected unexpected rejection'):
                self.submit(work)
        self.assertIs(self.pool, pool)
        inner_error = inner.exception(timeout=3)
        work.assert_not_called()
        self.assertIsInstance(inner_error, WorkerStartError)
        self.assertEqual(self.submit(lambda: 42).result(timeout=3), 42)
