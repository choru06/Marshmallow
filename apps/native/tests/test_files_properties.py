import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_properties import inspect_entry, property_identity


class PropertiesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cancel = Event()
        self.file = self.root / '한글.blend'
        self.file.write_bytes(b'abc')

    def inspect(self, path, **kwargs):
        return inspect_entry(str(path), property_identity(path.lstat()), self.cancel, **kwargs)

    def test_file_metadata(self):
        self.file.chmod(0o640)
        result = self.inspect(self.file)
        self.assertEqual(result['kind'], 'file')
        self.assertEqual(result['sizeBytes'], '3')
        self.assertEqual(result['allocatedBytes'], str(self.file.stat().st_blocks * 512))
        self.assertEqual(result['permissions'], '-rw-r----- (0640)')
        self.assertEqual(result['uid'], str(os.getuid()))
        self.assertEqual(result['path'], str(self.file))
        self.assertTrue(result['modified'])

    def test_nested_hidden_and_empty_folders(self):
        (self.root / 'empty').mkdir()
        (self.root / 'nested').mkdir()
        (self.root / 'nested/.hidden').write_bytes(b'1234')
        result = self.inspect(self.root)
        self.assertEqual(result['kind'], 'directory')
        self.assertEqual(result['sizeBytes'], '7')
        self.assertEqual(result['files'], 2)
        self.assertEqual(result['folders'], 2)
        self.assertFalse(result['partial'])

    def test_links_and_fifo_not_followed(self):
        (self.root / 'loop').symlink_to(self.root)
        os.mkfifo(self.root / 'pipe')
        result = self.inspect(self.root)
        self.assertEqual(result['files'], 1)
        self.assertEqual(result['skipped'], 2)
        self.assertTrue(result['partial'])
        with self.assertRaises(ValueError):
            self.inspect(self.root / 'loop')
        with self.assertRaises(ValueError):
            self.inspect(self.root / 'pipe')

    def test_entry_limit_is_explicit(self):
        for i in range(5):
            (self.root / str(i)).touch()
        result = self.inspect(self.root, limit=2)
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])
        self.assertEqual(result['files'], 2)

    def test_depth_limit_is_explicit(self):
        (self.root / 'a').mkdir()
        (self.root / 'a/b').mkdir()
        (self.root / 'a/b/data').write_bytes(b'123')
        result = self.inspect(self.root, max_depth=1)
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])
        self.assertEqual(result['sizeBytes'], '3')

    def test_cancel_and_stale_entry(self):
        expected = property_identity(self.file.stat())
        self.file.write_bytes(b'new contents')
        with self.assertRaises(ValueError):
            inspect_entry(str(self.file), expected, self.cancel)
        self.cancel.set()
        with self.assertRaises(RuntimeError):
            self.inspect(self.root)

    def test_directory_change_during_walk_is_partial(self):
        original = os.scandir
        def scan(fd):
            (self.root / 'new').touch()
            return original(fd)
        with patch('apps.native.files_properties.os.scandir', side_effect=scan):
            result = self.inspect(self.root)
        self.assertTrue(result['changed'])
        self.assertTrue(result['partial'])

    def test_replaced_root_is_rejected(self):
        folder = self.root / 'folder'
        folder.mkdir()
        expected = property_identity(folder.stat())
        folder.rename(self.root / 'old')
        folder.mkdir()
        with self.assertRaises(ValueError):
            inspect_entry(str(folder), expected, self.cancel)

    def test_exact_nested_entry_limit_is_complete(self):
        (self.root / 'nested').mkdir()
        (self.root / 'nested/data').write_bytes(b'123')
        result = self.inspect(self.root, limit=3)
        self.assertFalse(result['partial'])
        self.assertEqual(result['sizeBytes'], '6')

    def test_time_budget_and_hardlinks(self):
        os.link(self.file, self.root / 'hardlink')
        result = self.inspect(self.root)
        self.assertEqual(result['files'], 2)
        self.assertEqual(result['sizeBytes'], '6')
        with patch('apps.native.files_properties.time.monotonic', side_effect=[0.0, 3.0]):
            result = self.inspect(self.root)
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])
        self.assertEqual(result['files'], 0)
