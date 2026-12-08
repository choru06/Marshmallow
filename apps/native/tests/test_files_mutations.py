import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_mutations import (create_folder, directory_identity,
                                         entry_identity, rename_entry, validate_name)


class MutationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.identity = directory_identity(self.root.lstat())

    def create(self, name):
        create_folder(str(self.root), self.identity, name)

    def rename(self, old, new, expected=None):
        if expected is None:
            expected = entry_identity((self.root / old).lstat())
        rename_entry(str(self.root), self.identity, old, expected, new)

    def test_create_and_rename_preserve_content(self):
        self.create('새 폴더')
        self.assertTrue((self.root / '새 폴더').is_dir())
        (self.root / '새 폴더' / '내용.txt').write_text('hello')
        self.rename('새 폴더', '작업 # 100%')
        self.assertFalse((self.root / '새 폴더').exists())
        self.assertEqual((self.root / '작업 # 100%' / '내용.txt').read_text(), 'hello')
        (self.root / 'a.txt').write_text('original')
        self.rename('a.txt', '한글.txt')
        self.assertEqual((self.root / '한글.txt').read_text(), 'original')

    def test_collision_never_replaces_existing_entry(self):
        (self.root / 'source').write_text('original')
        (self.root / 'target').write_text('destination')
        (self.root / 'folder').mkdir()
        (self.root / 'link').symlink_to(self.root / 'missing')
        for name in ('target', 'folder', 'link'):
            with self.assertRaises(FileExistsError):
                self.create(name)
            with self.assertRaises(FileExistsError):
                self.rename('source', name)
        self.assertEqual((self.root / 'source').read_text(), 'original')
        self.assertEqual((self.root / 'target').read_text(), 'destination')
        self.assertTrue((self.root / 'link').is_symlink())

    def test_invalid_names_and_unsupported_entries(self):
        for name in ('', '.', '..', '../x', '/absolute', ' a', 'a ', 'a\0b', 'a\nb', 'a\u202eb', '한' * 86):
            with self.assertRaises(ValueError):
                validate_name(name)
            with self.assertRaises(ValueError):
                self.create(name)
        (self.root / 'link').symlink_to(self.root / 'missing')
        os.mkfifo(self.root / 'pipe')
        for name in ('link', 'pipe'):
            with self.assertRaises(ValueError):
                self.rename(name, 'new')
        self.assertFalse((self.root / 'new').exists())

    def test_stale_source_and_directory_rejected(self):
        source = self.root / 'old'
        source.write_text('original')
        expected = entry_identity(source.lstat())
        source.write_text('changed size')
        with self.assertRaises(ValueError):
            self.rename('old', 'new', expected)
        self.assertEqual(source.read_text(), 'changed size')
        self.root.rename(self.root / '..' / (self.root.name + '-old'))
        moved = self.root.parent / (self.root.name + '-old')
        try:
            self.root.mkdir()
            with self.assertRaises(ValueError):
                self.create('new')
            self.assertFalse((self.root / 'new').exists())
        finally:
            (moved / 'old').unlink()
            moved.rmdir()

    def test_unsupported_rename_has_no_overwrite_fallback(self):
        (self.root / 'source').write_text('original')
        with patch('ctypes.CDLL', return_value=object()):
            with self.assertRaises(OSError) as error:
                self.rename('source', 'new')
            self.assertEqual(error.exception.errno, errno.ENOSYS)
        self.assertEqual((self.root / 'source').read_text(), 'original')
        self.assertFalse((self.root / 'new').exists())
