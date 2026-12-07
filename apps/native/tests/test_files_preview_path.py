"""A pinned file can survive an ancestor rename: recheck the requested path."""
import base64
import gzip
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_preview import file_identity, read_preview, verified_file
from apps.native.files_preview_cache import PreviewCache
from test_files_blend_preview import fixture


class PreviewPathTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'project'
        self.folder.mkdir()
        self.replacement = self.root / 'replacement'
        self.replacement.mkdir()
        self.retired = self.root / 'retired'

    def pair(self, name, old, new):
        path = self.folder / name
        path.write_bytes(old)
        (self.replacement / name).write_bytes(new)
        return str(path), file_identity(path.stat())

    def swap(self):
        self.folder.rename(self.retired)
        self.replacement.rename(self.folder)

    def decode(self, path, expected):
        result = read_preview(path, expected)
        return {'kind': 'image', 'source': 'data:image/png;base64,'
                + base64.b64encode(result['data']).decode('ascii')}

    def test_pinned_read_rejects_ancestor_replacement(self):
        path, expected = self.pair('asset.txt', b'old text', b'new text')
        with self.assertRaises(ValueError):
            with verified_file(path, expected) as (fd, _):
                self.swap()
                # The child inode and all its identity fields are unchanged.
                self.assertEqual(file_identity(os.fstat(fd)), expected)
                self.assertEqual(os.read(fd, 8), b'old text')
        self.assertEqual(read_preview(path, file_identity(os.lstat(path)))['text'], 'new text')

    def test_cache_hit_rejects_ancestor_swap_during_verification(self):
        old = gzip.compress(fixture())
        new = gzip.compress(fixture(pixels=b'\x00\xff\x00\xff\xff\xff\x00\xff'))
        path, expected = self.pair('scene.blend', old, new)
        cache = PreviewCache()
        previous = cache.load(path, expected, self.decode)
        original_fstat = os.fstat
        calls = 0

        def replace_at_final_check(fd):
            nonlocal calls
            info = original_fstat(fd)
            calls += 1
            if calls == 3:
                self.swap()
                self.assertEqual(file_identity(info), expected)
            return info

        with patch('os.fstat', side_effect=replace_at_final_check):
            with self.assertRaises(ValueError):
                cache.load(path, expected, self.decode)
        self.assertEqual(calls, 3)
        self.assertEqual(len(cache._items), 0)
        current = cache.load(path, file_identity(os.lstat(path)), self.decode)
        self.assertNotEqual(current['source'], previous['source'])

    def test_cache_miss_rechecks_path_after_decoder_returns(self):
        path, expected = self.pair('scene.blend', gzip.compress(fixture()),
                                   gzip.compress(fixture(pixels=b'\x00\xff\x00\xff\xff\xff\x00\xff')))
        cache = PreviewCache()

        def decode_and_replace(path, expected):
            result = self.decode(path, expected)
            self.swap()
            self.assertEqual(file_identity((self.retired / 'scene.blend').stat()), expected)
            return result

        with self.assertRaises(ValueError):
            cache.load(path, expected, decode_and_replace)
        self.assertEqual(len(cache._items), 0)
        self.assertEqual(cache._bytes, 0)
        fresh = file_identity(os.lstat(path))
        result = cache.load(path, fresh, self.decode)
        self.assertEqual(result, self.decode(path, fresh))
        self.assertEqual(cache.load(path, fresh, self.decode), result)
