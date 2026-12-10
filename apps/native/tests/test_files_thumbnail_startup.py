"""Failed executor startup must not wedge or poison viewport thumbnails."""
from concurrent.futures import ThreadPoolExecutor
from threading import Thread
import unittest
from unittest.mock import Mock, patch

from apps.native.files_thumbnail_window import ThumbnailWindow
from apps.native import files_thumbnail_window as thumbnails

SOURCE = 'data:image/png;base64,AAAA'
A = ('/work/a.blend', (1, 2, 3, 4, 5))
B = ('/work/b.png', (1, 3, 3, 4, 5))


class ThumbnailStartupTests(unittest.TestCase):
    def setUp(self):
        self.window = ThumbnailWindow()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(lambda: self.pool.shutdown(wait=True, cancel_futures=True))
        self.load = Mock(return_value={'source': SOURCE})
        self.decode = Mock()

    def submit(self):
        self.pool, job, future = thumbnails.submit_thumbnail(self.window, self.pool, self.load, self.decode)
        return job, future

    def test_failed_start_keeps_visible_images_and_retries_same_key(self):
        self.window.set_visible([A, B])
        self.assertTrue(self.window.finish(self.window.next_job(), SOURCE))
        old_pool = self.pool
        retired = []

        def fail_start(_thread):
            retired.append((self.window.pending, self.window.pending_cancel))
            raise RuntimeError('no thread')

        with patch.object(Thread, 'start', fail_start):
            self.assertEqual(self.submit(), (None, None))
        old_job, cancel = retired[0]
        self.assertTrue(cancel.is_set())
        self.assertIsNone(self.window.pending)
        self.assertIsNone(self.window.pending_cancel)
        self.assertEqual(self.window.source(A[0]), SOURCE)
        self.assertIsNone(self.window.visible[B])
        self.assertIsNot(self.pool, old_pool)
        with self.assertRaises(RuntimeError):
            old_pool.submit(lambda: None)
        self.load.assert_not_called()

        job, future = self.submit()
        self.assertEqual(job[1], B)
        self.assertNotEqual(job, old_job)
        self.assertFalse(self.window.finish(old_job, SOURCE))
        self.assertTrue(self.window.finish(job, future.result(timeout=5)['source']))
        self.assertEqual(self.window.source(B[0]), SOURCE)
        self.load.assert_called_once()

    def test_repeated_failure_does_not_enqueue_more_than_one_attempt_per_call(self):
        self.window.set_visible([A, B])
        retired = []
        with patch.object(Thread, 'start', side_effect=OSError('no thread')) as start:
            for _ in range(8):
                retired.append(self.pool)
                self.assertEqual(self.submit(), (None, None))
                self.assertIsNone(self.window.pending)
            self.assertEqual(start.call_count, 8)
        for pool in retired:
            with self.assertRaises(RuntimeError):
                pool.submit(lambda: None)
        self.load.assert_not_called()
        job, future = self.submit()
        self.assertEqual(job[1], A)
        self.assertTrue(self.window.finish(job, future.result(timeout=5)['source']))
        self.load.assert_called_once()

    def test_occupied_slot_never_submits_second_job(self):
        self.window.set_visible([A, B])
        job, future = self.submit()
        self.assertIsNotNone(future)
        pool = self.pool
        self.assertEqual(self.submit(), (None, None))
        self.assertIs(self.pool, pool)
        self.assertEqual(self.window.pending, job)
        self.assertTrue(self.window.finish(job, future.result(timeout=5)['source']))
        self.load.assert_called_once()

    def test_decode_failure_remains_attempted_not_startup_retry(self):
        self.window.set_visible([A])
        self.load.side_effect = ValueError('malformed image')
        pool = self.pool
        job, future = self.submit()
        with self.assertRaisesRegex(ValueError, 'malformed image'):
            future.result(timeout=5)
        self.assertTrue(self.window.finish(job, ''))
        self.assertEqual(self.submit(), (None, None))
        self.assertIs(self.pool, pool)
        self.load.assert_called_once()
