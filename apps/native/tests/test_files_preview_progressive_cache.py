import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from apps.native.files_preview import file_identity, PreviewPathChanged, read_preview
from apps.native.files_preview_cache import PreviewCache

PREFIX = 'data:image/png;base64,'


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = PreviewCache(max_entries=2, max_bytes=120)
        self.image = {'kind': 'image', 'source': PREFIX + 'AAAA', 'imageInfo': {'sampling': 'box'}}
        self.decode = Mock(return_value=self.image)

    def pair(self, name):
        path = self.root / name
        path.write_bytes(b'fixture')
        return str(path), file_identity(path.stat())

    def load(self, pair, **kwargs):
        return self.cache.load(*pair, self.decode, **kwargs)

    def test_image_and_channel_hits_isolate_metadata(self):
        pair = self.pair('a.png')
        first = self.load(pair)
        first['imageInfo']['sampling'] = 'bad'
        hit = self.load(pair)
        self.assertEqual(hit['imageInfo']['sampling'], 'box')
        hit['imageInfo']['sampling'] = 'bad'
        channel = Mock(return_value=PREFIX + 'BBBB')
        for _ in range(3):
            self.assertEqual(self.cache.load_channel(*pair, self.image['source'], 'r', channel), PREFIX + 'BBBB')
        self.assertEqual(self.load(pair)['imageInfo']['sampling'], 'box')
        self.assertEqual(self.decode.call_count, 1)
        self.assertEqual(channel.call_count, 1)
        self.cache.load_channel(*pair, PREFIX + 'CCCC', 'r', channel)
        self.assertEqual(channel.call_count, 2)

    def test_shared_budget_and_lru(self):
        a, b, c = (self.pair(n + '.png') for n in 'abc')
        self.cache = PreviewCache(max_entries=2, max_bytes=80)
        self.load(a)
        self.load(b)
        self.load(a)
        channel = Mock(return_value=PREFIX + 'BBBBBBBBBB')
        self.cache.load_channel(*a, self.image['source'], 'r', channel)
        self.assertLessEqual(self.cache._bytes, 80)
        self.assertEqual(len(self.cache._items), 1)
        self.load(c)
        self.assertLessEqual(self.cache._bytes, 80)
        self.load(b)
        self.assertEqual(self.decode.call_count, 4)
        self.assertLessEqual(len(self.cache._items), 2)

    def test_stale_permission_and_replaced_path(self):
        pair = self.pair('a.png')
        self.load(pair)
        with patch('apps.native.files_preview.os.open', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.load(pair)
        self.assertEqual(self.cache._bytes, 0)
        self.load(pair)
        Path(pair[0]).write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.load(pair)
        self.assertEqual(self.cache._bytes, 0)
        fresh = (pair[0], file_identity(Path(pair[0]).stat()))
        self.load(fresh)
        Path(pair[0]).unlink()
        Path(pair[0]).symlink_to(self.root / 'missing')
        with self.assertRaises(ValueError):
            self.load(fresh)
        self.assertEqual(self.cache._bytes, 0)

    def test_replacement_during_publication_or_decode(self):
        for stage in ('publish', 'final', 'failure'):
            pair = self.pair(stage + '.png')
            published = []
            def decode(path, expected, *, publish=None, cancelled=None):
                if stage != 'publish':
                    publish(self.image)
                Path(path).write_bytes(b'replacement')
                if stage == 'publish':
                    publish(self.image)
                if stage == 'failure':
                    raise ValueError('decode failed')
                return self.image
            with self.assertRaises(PreviewPathChanged):
                self.cache.load(*pair, decode, publish=published.append)
            self.assertEqual(len(published), int(stage != 'publish'))
            self.assertEqual(self.cache._bytes, 0)

    def test_ancestor_replacement_during_read(self):
        folder = self.root / 'folder'
        folder.mkdir()
        path = folder / 'a.txt'
        path.write_bytes(b'old')
        expected = file_identity(path.stat())
        real_read = os.read
        def replace(fd, count):
            data = real_read(fd, count)
            if data and folder.exists() and not (self.root / 'retired').exists():
                folder.rename(self.root / 'retired')
                folder.mkdir()
                path.write_bytes(b'new')
            return data
        with patch('apps.native.files_preview.os.read', side_effect=replace):
            with self.assertRaises(PreviewPathChanged):
                read_preview(str(path), expected)

    def test_cancel_close_oversize_and_text_not_retained(self):
        pair = self.pair('a.png')
        stop = Event()
        def decode(path, expected, **kwargs):
            stop.set()
            return self.image
        with self.assertRaisesRegex(ValueError, 'cancelled'):
            self.cache.load(*pair, decode, cancelled=stop.is_set)
        self.assertEqual(self.cache._bytes, 0)
        txt = self.pair('a.txt')
        text = Mock(return_value={'kind': 'text', 'text': 'secret'})
        self.cache.load(*txt, text)
        self.cache.load(*txt, text)
        self.assertEqual(text.call_count, 2)
        self.decode.return_value = dict(self.image, source=PREFIX + 'x' * 150)
        self.load(pair)
        self.load(pair)
        self.assertEqual(self.decode.call_count, 2)
        self.assertEqual(self.cache._bytes, 0)
        def close(path, expected, **kwargs):
            self.cache.close()
            return self.image
        self.cache.load(*pair, close)
        self.assertEqual(self.cache._bytes, 0)
        self.assertFalse(self.cache._items)

    def test_cancel_during_file_read(self):
        path = self.root / 'large.png'
        path.write_bytes(b'\x89PNG\r\n\x1a\n' + b'x' * (128 * 1024))
        expected = file_identity(path.stat())
        stop = Event()
        real_read = os.read
        calls = []
        def read(fd, count):
            calls.append(count)
            data = real_read(fd, count)
            stop.set()
            return data
        with patch('apps.native.files_preview.os.read', side_effect=read):
            with self.assertRaisesRegex(ValueError, 'preview cancelled'):
                read_preview(str(path), expected, cancelled=stop.is_set)
        self.assertEqual(calls, [65536])

    def test_hit_revalidates_without_reading_content(self):
        pair = self.pair('a.png')
        self.load(pair)
        with patch('apps.native.files_preview.os.read', side_effect=AssertionError('cache read content')):
            self.assertEqual(self.load(pair), self.image)
        self.assertEqual(self.decode.call_count, 1)

    def test_cancelled_channel_does_not_enter_cache(self):
        pair = self.pair('a.png')
        self.load(pair)
        stop = Event()
        def channel(source, mode):
            stop.set()
            return PREFIX + 'BBBB'
        with self.assertRaisesRegex(ValueError, 'cancelled'):
            self.cache.load_channel(*pair, self.image['source'], 'r', channel, cancelled=stop.is_set)
        self.assertEqual(self.cache._bytes, len(self.image['source']))
        self.assertEqual(self.cache._items[pair][1], {})

    def test_progressive_cache_stores_only_final(self):
        pair = self.pair('a.png')
        published = []
        def decode(path, expected, *, publish=None, cancelled=None):
            publish(dict(self.image, source=PREFIX + 'FAST'))
            return self.image
        self.cache.load(*pair, decode, publish=published.append)
        self.assertEqual(len(published), 1)
        self.assertEqual(self.load(pair)['source'], self.image['source'])
        self.assertEqual(self.decode.call_count, 0)
        self.assertEqual(self.cache._bytes, len(self.image['source']))


    def test_channel_hit_revalidates_and_invalidates_group(self):
        pair = self.pair('a.png')
        self.load(pair)
        channel = Mock(return_value=PREFIX + 'BBBB')
        self.cache.load_channel(*pair, self.image['source'], 'r', channel)
        with patch('apps.native.files_preview.os.read', side_effect=AssertionError('content read')):
            self.assertEqual(self.cache.load_channel(*pair, self.image['source'], 'r', channel), PREFIX + 'BBBB')
        Path(pair[0]).write_bytes(b'new content')
        with self.assertRaises(PreviewPathChanged):
            self.cache.load_channel(*pair, self.image['source'], 'r', channel)
        self.assertEqual(channel.call_count, 1)
        self.assertEqual(self.cache._bytes, 0)

    def test_channel_decode_rechecks_on_success_and_failure(self):
        for fails in (False, True):
            pair = self.pair(str(fails) + '.png')
            self.load(pair)
            def channel(source, mode):
                Path(pair[0]).write_bytes(b'changed')
                if fails:
                    raise ValueError('decode failed')
                return PREFIX + 'BBBB'
            with self.assertRaises(PreviewPathChanged):
                self.cache.load_channel(*pair, self.image['source'], 'g', channel)
            self.assertEqual(self.cache._bytes, 0)

    def test_publication_rechecks_read_access(self):
        for stage in ('publish', 'final', 'failure'):
            pair = self.pair(stage + '.png')
            published = []
            def decode(path, expected, *, publish=None):
                if stage != 'publish':
                    publish(self.image)
                if stage == 'publish':
                    publish(self.image)
                if stage == 'failure':
                    raise ValueError('decode failed')
                return self.image
            real_open = os.open
            attempts = 0
            def open_file(path, flags, *args):
                nonlocal attempts
                if str(path).startswith('/proc/self/fd/'):
                    attempts += 1
                    if stage == 'publish' or attempts > 1:
                        raise PermissionError('read denied')
                return real_open(path, flags, *args)
            with patch('apps.native.files_preview.os.open', side_effect=open_file):
                with self.assertRaises(PreviewPathChanged):
                    self.cache.load(*pair, decode, publish=published.append)
            self.assertEqual(len(published), int(stage != 'publish'))
            self.assertEqual(self.cache._bytes, 0)

    def test_channel_lru_replaces_old_channel_without_redecoding_image(self):
        pair = self.pair('a.png')
        size = len(self.image['source'])
        self.cache = PreviewCache(max_entries=2, max_bytes=3 * size)
        self.load(pair)
        channel = Mock(side_effect=lambda source, mode: PREFIX + mode * 4)
        for mode in ('r', 'g', 'r', 'b', 'r', 'b'):
            self.assertEqual(self.cache.load_channel(*pair, self.image['source'], mode, channel), PREFIX + mode * 4)
        self.assertEqual(channel.call_count, 3)
        self.assertEqual(list(self.cache._items[pair][1]), ['r', 'b'])
        self.assertEqual(self.cache._bytes, 3 * size)
        self.assertEqual(self.load(pair), self.image)
        self.assertEqual(self.decode.call_count, 1)
        # A channel too large to coexist with the base must not evict it.
        self.cache.load_channel(*pair, self.image['source'], 'a', lambda *_: PREFIX + 'x' * 1000)
        self.assertEqual(self.cache._bytes, 3 * size)
        self.assertEqual(self.load(pair), self.image)

    def test_channel_read_permission_failure_evicts_group(self):
        pair = self.pair('a.png')
        self.load(pair)
        channel = Mock(return_value=PREFIX + 'BBBB')
        self.cache.load_channel(*pair, self.image['source'], 'r', channel)
        with patch('apps.native.files_preview.os.open', side_effect=PermissionError):
            with self.assertRaises(PreviewPathChanged):
                self.cache.load_channel(*pair, self.image['source'], 'r', channel)
        self.assertEqual(channel.call_count, 1)
        self.assertEqual(self.cache._bytes, 0)

if __name__ == '__main__':
    unittest.main()
