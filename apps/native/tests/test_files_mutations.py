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

    def test_postcommit_sync_failure_preserves_folder_and_renamed_file(self):
        for kind in ('mkdir', 'rename'):
            with self.subTest(kind=kind):
                target = self.root / kind
                if kind == 'rename':
                    (self.root / 'source').write_text('original')
                with patch('apps.native.files_mutations.os.fsync', side_effect=OSError(errno.EIO, 'sync failed')):
                    with self.assertRaises(RuntimeError) as error:
                        self.create(kind) if kind == 'mkdir' else self.rename('source', kind)
                self.assertEqual(type(error.exception).__name__, 'MutationCheckRequired')
                if kind == 'mkdir':
                    self.assertTrue(target.is_dir())
                else:
                    self.assertEqual(target.read_text(), 'original')
                    self.assertFalse((self.root / 'source').exists())

    def test_success_syncs_new_folder_then_parent_and_rename_parent(self):
        sync = os.fsync
        calls = []
        def record(fd):
            calls.append(os.fstat(fd).st_ino)
            sync(fd)
        with patch('apps.native.files_mutations.os.fsync', side_effect=record):
            self.create('new')
            self.assertEqual(calls, [(self.root / 'new').stat().st_ino, self.root.stat().st_ino])
            calls.clear()
            self.rename('new', 'renamed')
            self.assertEqual(calls, [self.root.stat().st_ino])

    def test_folder_replaced_by_symlink_during_creation_is_not_success(self):
        mkdir = os.mkdir
        destination = self.root / 'new'
        retired = self.root / 'retired'
        def replace(name, *args, **kwargs):
            mkdir(name, *args, **kwargs)
            if name == 'new':
                destination.rename(retired)
                destination.symlink_to(retired, target_is_directory=True)
        with patch('apps.native.files_mutations.os.mkdir', side_effect=replace), self.assertRaises(RuntimeError):
            self.create('new')
        self.assertTrue(destination.is_symlink())
        self.assertTrue(retired.is_dir())

    def test_postcommit_destination_replacement_is_preserved(self):
        sync = os.fsync
        for kind in ('mkdir', 'rename'):
            with self.subTest(kind=kind):
                target = self.root / kind
                retired = self.root / (kind + '-original')
                if kind == 'rename':
                    (self.root / 'source').write_text('original')
                def replace(fd):
                    sync(fd)
                    if os.fstat(fd).st_ino == self.identity[1]:
                        target.rename(retired)
                        target.write_text('external')
                with patch('apps.native.files_mutations.os.fsync', side_effect=replace), self.assertRaises(RuntimeError):
                    self.create(kind) if kind == 'mkdir' else self.rename('source', kind)
                self.assertEqual(target.read_text(), 'external')
                if kind == 'mkdir':
                    self.assertTrue(retired.is_dir())
                else:
                    self.assertEqual(retired.read_text(), 'original')

    def test_postcommit_parent_replacement_is_not_success(self):
        sync = os.fsync
        for kind in ('mkdir', 'rename'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder:
                root = Path(folder) / 'parent'
                root.mkdir()
                retired = root.with_name('retired')
                identity = directory_identity(root.lstat())
                if kind == 'rename':
                    (root / 'source').write_text('original')
                    expected = entry_identity((root / 'source').lstat())
                def replace(fd):
                    sync(fd)
                    if os.fstat(fd).st_ino == identity[1]:
                        root.rename(retired)
                        root.mkdir()
                with patch('apps.native.files_mutations.os.fsync', side_effect=replace), self.assertRaises(RuntimeError):
                    if kind == 'mkdir':
                        create_folder(str(root), identity, 'new')
                    else:
                        rename_entry(str(root), identity, 'source', expected, 'new')
                self.assertEqual(list(root.iterdir()), [])
                self.assertTrue((retired / 'new').exists())

    def test_rename_source_replacement_at_syscall_is_not_success(self):
        from types import SimpleNamespace
        import ctypes
        source = self.root / 'source'
        source.write_text('original')
        real = ctypes.CDLL(None, use_errno=True).renameat2
        real.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        real.restype = ctypes.c_int
        def raced(*args):
            source.rename(self.root / 'retired')
            source.write_text('external')
            return real(*args)
        with patch('apps.native.files_mutations.ctypes.CDLL', return_value=SimpleNamespace(renameat2=raced)):
            with self.assertRaises(RuntimeError):
                self.rename('source', 'new')
        self.assertEqual((self.root / 'retired').read_text(), 'original')
        self.assertEqual((self.root / 'new').read_text(), 'external')
