"""Retired viewport work cooperatively stops without admitting another job."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from apps.native.files_preview import file_identity, read_preview
from apps.native.files_preview_cache import PreviewCache
from apps.native.files_thumbnail_window import ThumbnailWindow

SOURCE = 'data:image/png;base64,AAAA'
A = ('/work/a.png', (1, 2, 3, 4, 5))
B = ('/work/b.png', (1, 3, 3, 4, 5))


class ThumbnailCancellationTests(unittest.TestCase):
    def test_retired_viewport_cancels_without_freeing_the_slot(self):
        window = ThumbnailWindow()
        window.set_visible([A, B])
        job = window.next_job()
        cancel = window.pending_cancel
        self.assertFalse(cancel.is_set())
        window.set_visible([B])
        self.assertTrue(cancel.is_set())
        window.set_visible([A, B])
        self.assertTrue(cancel.is_set())
        self.assertIsNone(window.next_job())
        self.assertFalse(window.finish(job, SOURCE))
        self.assertIsNone(window.pending_cancel)
        fresh = window.next_job()
        self.assertNotEqual(job, fresh)
        self.assertFalse(window.pending_cancel.is_set())
        self.assertIsNot(window.pending_cancel, cancel)
        self.assertTrue(window.finish(fresh, SOURCE))

    def test_refresh_preserves_current_job_and_cancels_changed_identity(self):
        window = ThumbnailWindow()
        window.set_visible([A, B])
        job = window.next_job()
        cancel = window.pending_cancel
        window.retain_current(dict([A]))
        self.assertFalse(cancel.is_set())
        window.retain_current({A[0]: B[1]})
        self.assertTrue(cancel.is_set())
        self.assertIsNone(window.next_job())
        self.assertFalse(window.finish(job, SOURCE))

    def test_reset_cancels_even_if_same_path_returns(self):
        window = ThumbnailWindow()
        window.set_visible([A])
        job = window.next_job()
        cancel = window.pending_cancel
        window.reset()
        window.reset()
        window.set_visible([A])
        self.assertTrue(cancel.is_set())
        self.assertFalse(window.finish(job, SOURCE))
        self.assertIsNone(window.pending_cancel)
        new = window.next_job()
        self.assertFalse(window.pending_cancel.is_set())
        self.assertFalse(window.finish(job, SOURCE))
        self.assertIsNotNone(window.pending_cancel)
        self.assertTrue(window.finish(new, SOURCE))

    def test_worker_stops_real_read_before_next_chunk_and_does_not_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'large.png'
            path.write_bytes(b'\x89PNG\r\n\x1a\n' + bytes(150000))
            key = str(path), file_identity(path.stat())
            window, cache = ThumbnailWindow(), PreviewCache()
            window.set_visible([key])
            job = window.next_job()
            entered, release = Event(), Event()
            real_read = os.read
            reads = []

            def read(fd, count):
                data = real_read(fd, count)
                reads.append(count)
                entered.set()
                if not release.wait(5):
                    raise RuntimeError('test worker stalled')
                return data

            def decode(path, expected, *, cancelled):
                read_preview(path, expected, cancelled=cancelled)
                return {'kind': 'image', 'source': SOURCE}

            with patch('apps.native.files_preview.os.read', side_effect=read), ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(cache.load, *job[1], decode, cancelled=window.pending_cancel.is_set)
                try:
                    self.assertTrue(entered.wait(5))
                    window.set_visible([])
                    self.assertIsNone(window.next_job())
                finally:
                    release.set()
                with self.assertRaisesRegex(ValueError, 'preview cancelled'):
                    future.result(timeout=5)
            self.assertEqual(reads, [65536])
            self.assertEqual(cache._bytes, 0)
            self.assertFalse(cache._items)
            self.assertFalse(window.finish(job, ''))
            window.set_visible([key])
            fresh = window.next_job()
            result = cache.load(*fresh[1], decode, cancelled=window.pending_cancel.is_set)
            self.assertTrue(window.finish(fresh, result['source']))
            self.assertEqual(window.source(str(path)), SOURCE)


if __name__ == '__main__':
    unittest.main()
