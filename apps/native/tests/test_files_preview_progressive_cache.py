import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from apps.native.files_preview import file_identity, PreviewPathChanged, read_preview
from apps.native.files_preview_cache import PreviewCache

PREFIX = 'data:image/png;base64,'


class ProgressiveCacheTests(unittest.TestCase):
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

