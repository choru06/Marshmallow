import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from apps.native.files_preview import file_identity, read_preview, preview_kind
from apps.native.files_preview_cache import PreviewCache
from test_files_blend_preview import fixture


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.result = {'kind': 'image', 'source': 'data:image/png;base64,AAAA', 'width': 1}
        self.decode = Mock(return_value=self.result)
        self.cache = PreviewCache(max_entries=2, max_bytes=60)

    def file(self, name):
        path = self.root / name
        path.write_bytes(b'file')
        return str(path), file_identity(path.stat())

    def load(self, pair):
        return self.cache.load(*pair, self.decode)

    def test_hits_and_lru(self):
        a, b, c = (self.file(n + '.png') for n in 'abc')
        self.load(a)
        self.load(b)
        hit = self.load(a)
        hit['width'] = 99
        self.assertEqual(self.load(a)['width'], 1)
        self.load(c)
        self.load(a)
        self.assertEqual(self.decode.call_count, 3)
        self.load(b)
        self.assertEqual(self.decode.call_count, 4)

    def test_byte_limit_and_uncached_text(self):
        self.cache = PreviewCache(max_entries=12, max_bytes=30)
        a, b = self.file('a.png'), self.file('b.blend')
        self.load(a)
        self.load(b)
        self.load(a)
        self.assertEqual(self.decode.call_count, 3)
        self.decode.return_value = {'kind': 'text', 'text': 'private'}
        text = self.file('c.txt')
        self.load(text)
        self.load(text)
        self.assertEqual(self.decode.call_count, 5)
        self.decode.return_value = dict(self.result, source='data:image/png;base64,' + 'x'*100)
        self.load(b)
        self.load(b)
        self.assertEqual(self.decode.call_count, 7)

    def test_stale_or_replaced_never_reuses(self):
        a = self.file('a.png')
        self.load(a)
        path = Path(a[0])
        path.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.load(a)
        fresh = (str(path), file_identity(path.stat()))
        self.load(fresh)
        path.unlink()
        path.symlink_to(self.root / 'missing')
        with self.assertRaises(ValueError):
            self.load(fresh)
        self.assertEqual(self.decode.call_count, 2)

    def test_moved_compressed_file_rejects_old_cache_and_viewport_result(self):
        import base64
        import gzip
        from apps.native.files_thumbnail_window import ThumbnailWindow

        source = self.root / 'scene.blend'
        source.write_bytes(gzip.compress(fixture()))
        old = (str(source), file_identity(source.stat()))
        cache = PreviewCache()
        window = ThumbnailWindow()

        def decode(path, expected):
            result = read_preview(path, expected)
            return {'kind': 'image', 'source': 'data:image/png;base64,'
                    + base64.b64encode(result['data']).decode('ascii')}

        window.set_visible([old])
        job = window.next_job()
        result = cache.load(*old, decode)
        destination = self.root / 'moved.blend'
        source.rename(destination)
        fresh = (str(destination), file_identity(destination.stat()))
        window.reset()
        window.set_visible([fresh])
        self.assertFalse(window.finish(job, result['source']))
        with self.assertRaises(OSError):
            cache.load(*old, decode)
        current = cache.load(*fresh, decode)
        self.assertEqual(current, result)
        self.assertTrue(window.finish(window.next_job(), current['source']))
        self.assertEqual(window.source(str(source)), '')
        self.assertEqual(window.source(str(destination)), current['source'])

    def test_real_sparse_blend_and_link_rejection(self):
        path = self.root / '작업.BLEND'
        with path.open('wb') as file:
            file.write(fixture())
            file.truncate(8 * 1024**3)
        expected = file_identity(path.stat())
        self.assertEqual(preview_kind(path), 'blend')
        result = read_preview(str(path), expected)
        self.assertEqual(result['blendVersion'], '5.0')
        path.unlink()
        path.symlink_to(self.root / 'missing')
        with self.assertRaises(ValueError):
            read_preview(str(path), expected)
        path.unlink()
        os.mkfifo(path)
        with self.assertRaises(ValueError):
            read_preview(str(path), file_identity(path.lstat()))

    def test_channels_share_budget_and_evict_oldest_derivative(self):
        path = self.file('texture.png')
        self.cache = PreviewCache(max_bytes=80)
        source = self.load(path)['source']
        derive = Mock(side_effect=lambda source, mode: 'data:image/png;base64,' + mode * 4)
        for mode in ('r', 'g', 'r', 'b', 'r'):
            self.cache.load_channel(*path, source, mode, derive)
        self.assertEqual([call.args[1] for call in derive.call_args_list], ['r', 'g', 'b'])
        self.cache.load_channel(*path, source, 'g', derive)
        self.assertEqual(derive.call_count, 4)
        self.assertEqual(self.load(path)['source'], source)
        self.assertEqual(self.decode.call_count, 1)

    def test_channel_hits_recheck_read_access_without_content_reads(self):
        from unittest.mock import patch

        path = self.file('texture.png')
        source = self.load(path)['source']
        derive = Mock(return_value=source)
        self.cache.load_channel(*path, source, 'r', derive)
        with patch('os.read', side_effect=AssertionError('cache hit read content')):
            self.assertEqual(self.cache.load_channel(*path, source, 'r', derive), source)
        self.assertEqual(derive.call_count, 1)
        with patch('apps.native.files_preview.os.open', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.cache.load_channel(*path, source, 'r', derive)
        self.load(path)
        self.assertEqual(self.decode.call_count, 2)

    def test_cancelled_or_replaced_channel_is_not_published(self):
        from threading import Event

        path = self.file('texture.png')
        source = self.load(path)['source']
        cancelled = Event()

        def derive(source, mode):
            cancelled.set()
            return source

        with self.assertRaises(ValueError):
            self.cache.load_channel(*path, source, 'r', derive, cancelled=cancelled.is_set)
        next_decode = Mock(return_value=source)
        self.cache.load_channel(*path, source, 'r', next_decode)
        next_decode.assert_called_once()
        Path(path[0]).write_bytes(b'replaced')
        with self.assertRaises(ValueError):
            self.cache.load_channel(*path, source, 'r', next_decode)
