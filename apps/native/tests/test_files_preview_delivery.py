"""Worker results must still refer to the requested file when displayed."""
import base64
import gzip
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from apps.native import files_preview
from apps.native.files_preview_cache import PreviewCache
from apps.native.files_thumbnail_window import ThumbnailWindow
from test_files_blend_preview import fixture

SOURCE = 'data:image/png;base64,AAAA'


class PreviewDeliveryTests(unittest.TestCase):
    def test_completed_text_rejected_after_same_name_replacement(self):
        with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=1) as pool:
            path = Path(tmp) / '작업.txt'
            path.write_text('old')
            expected = files_preview.file_identity(path.stat())
            future = pool.submit(PreviewCache().load, str(path), expected, files_preview.read_preview)
            result = future.result()
            replacement = path.with_name('replacement')
            replacement.write_text('new')
            os.utime(replacement, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns))
            replacement.replace(path)
            with self.assertRaises(ValueError):
                files_preview.preview_for_display(str(path), expected, result)
            fresh = files_preview.file_identity(path.stat())
            result = files_preview.read_preview(str(path), fresh)
            self.assertEqual(files_preview.preview_for_display(str(path), fresh, result)['text'], 'new')

    def test_completed_blend_rejected_after_ancestor_replacement(self):
        with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=1) as pool:
            root = Path(tmp)
            folder = root / 'project'
            folder.mkdir()
            path = folder / 'scene.blend'
            path.write_bytes(gzip.compress(fixture(), mtime=0))
            expected = files_preview.file_identity(path.stat())

            def decode(path, expected):
                result = files_preview.read_preview(path, expected)
                return {'kind': 'image', 'source': 'data:image/png;base64,'
                        + base64.b64encode(result['data']).decode('ascii')}

            result = pool.submit(PreviewCache().load, str(path), expected, decode).result()
            folder.rename(root / 'retired')
            folder.mkdir()
            path.write_bytes(gzip.compress(fixture(pixels=b'\x00\xff\x00\xff\xff\xff\x00\xff'), mtime=0))
            self.assertEqual(files_preview.file_identity((root / 'retired' / path.name).stat()), expected)
            with self.assertRaises(ValueError):
                files_preview.preview_for_display(str(path), expected, result)

    def test_current_result_only_needs_one_metadata_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'note.txt'
            path.write_text('current')
            expected = files_preview.file_identity(path.stat())
            result = files_preview.read_preview(str(path), expected)
            with patch('os.open', side_effect=AssertionError('unexpected open')), \
                    patch('os.read', side_effect=AssertionError('unexpected read')), \
                    patch('os.lstat', wraps=os.lstat) as lookup:
                displayed = files_preview.preview_for_display(str(path), expected, result)
            lookup.assert_called_once_with(str(path))
            self.assertEqual(displayed, dict(result, name=path.name))
            self.assertNotIn('name', result)

    def test_scrolled_out_job_cannot_reappear_with_same_key(self):
        window = ThumbnailWindow()
        a, b = ('/work/a.png', (1, 2, 3, 4, 5)), ('/work/b.png', (1, 3, 3, 4, 5))
        window.set_visible([a, b])
        self.assertTrue(window.finish(window.next_job(), SOURCE))
        retired = window.next_job()
        window.set_visible([a])
        window.set_visible([a, b])
        self.assertIsNone(window.next_job())
        self.assertFalse(window.finish(retired, SOURCE))
        self.assertEqual(window.source(a[0]), SOURCE)
        self.assertEqual(window.source(b[0]), '')
        fresh = window.next_job()
        self.assertNotEqual(fresh, retired)
        self.assertFalse(window.finish(retired, SOURCE))
        self.assertTrue(window.finish(fresh, SOURCE))

    def test_viewport_overlap_keeps_inflight_job(self):
        window = ThumbnailWindow()
        a, b = ('/work/a.png', (1, 2, 3, 4, 5)), ('/work/b.png', (1, 3, 3, 4, 5))
        window.set_visible([a, b])
        job = window.next_job()
        window.set_visible([b, a])
        self.assertTrue(window.finish(job, SOURCE))
        self.assertEqual(window.source(a[0]), SOURCE)
        self.assertEqual(window.next_job()[1], b)
