import errno
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_copy import CopyCancelled
from apps.native.files_folder_copy import copy_folder, _rename_noreplace
from apps.native.files_mutations import directory_identity, entry_identity


class FolderCopyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / '작업'
        self.source.mkdir()
        (self.source / 'empty').mkdir()
        (self.source / 'nested').mkdir()
        (self.source / 'nested' / 'scene.blend').write_bytes(b'x' * 1500000)
        (self.source / '.hidden').write_bytes(b'abc')
        self.dest = self.root / 'target'
        self.dest.mkdir()
        self.target = self.dest / self.source.name
        self.cancel = Event()

    def copy(self, progress=None):
        return copy_folder(str(self.source), entry_identity(self.source.stat()),
                           str(self.dest), directory_identity(self.dest.stat()),
                           self.cancel, progress)

    def test_nested_hidden_empty_and_progress(self):
        reports = []
        self.assertTrue(self.copy(lambda done, total: reports.append((done, total))))
        self.assertEqual((self.target / 'nested/scene.blend').read_bytes(), b'x' * 1500000)
        self.assertEqual((self.target / '.hidden').read_bytes(), b'abc')
        self.assertTrue((self.target / 'empty').is_dir())
        self.assertTrue((self.source / 'nested/scene.blend').exists())
        self.assertEqual(reports[0], (0, 1500003))
        self.assertEqual(reports[-1], (1500003, 1500003))
        self.assertEqual(reports, sorted(reports))
        self.assertEqual(list(self.dest.iterdir()), [self.target])

    def test_collision_and_publication_race(self):
        self.target.mkdir()
        (self.target / 'original').write_text('keep')
        with self.assertRaises(FileExistsError):
            self.copy()
        self.assertEqual((self.target / 'original').read_text(), 'keep')
        (self.target / 'original').unlink()
        self.target.rmdir()
        def race(*args):
            self.target.symlink_to(self.root / 'missing')
            return _rename_noreplace(*args)
        with patch('apps.native.files_folder_copy._rename_noreplace', side_effect=race):
            with self.assertRaises(FileExistsError):
                self.copy()
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(list(self.dest.iterdir()), [self.target])

    def test_reject_nested_target_and_special_entries(self):
        with self.assertRaises(ValueError):
            copy_folder(str(self.source), entry_identity(self.source.stat()),
                        str(self.source / 'nested'), directory_identity((self.source / 'nested').stat()), self.cancel)
        link = self.source / 'link'
        link.symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.copy()
        link.unlink()
        os.mkfifo(link)
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_cancel_during_copy_leaves_no_published_folder(self):
        def progress(done, total):
            if done:
                self.cancel.set()
        with self.assertRaises(CopyCancelled):
            self.copy(progress)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual((self.source / '.hidden').read_bytes(), b'abc')

    def test_changed_source_after_copy_is_rejected(self):
        def progress(done, total):
            if done == total:
                (self.source / '.hidden').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.copy(progress)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual((self.source / '.hidden').read_bytes(), b'changed')

    def test_replaced_destination_is_rejected(self):
        old = self.root / 'old'
        def progress(done, total):
            if done == total:
                self.dest.rename(old)
                self.dest.mkdir()
        with self.assertRaises(ValueError):
            self.copy(progress)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(list(old.iterdir()), [])

    def test_limits_and_unsupported_rename(self):
        with patch('apps.native.files_folder_copy.MAX_ENTRIES', 2):
            with self.assertRaises(ValueError):
                self.copy()
        with patch('apps.native.files_folder_copy._rename_noreplace', side_effect=OSError(errno.ENOSYS, 'unsupported')):
            with self.assertRaises(OSError):
                self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_unexpected_staged_entry_is_never_published_or_deleted(self):
        added = []
        def progress(done, total):
            if done == total:
                stage = next(self.dest.glob('.mallow-folder-*'))
                unexpected = stage / self.source.name / 'external'
                unexpected.write_text('keep')
                added.append(unexpected)
        with self.assertRaises(OSError):
            self.copy(progress)
        self.assertFalse(self.target.exists())
        self.assertEqual(added[0].read_text(), 'keep')
        self.assertTrue(self.source.exists())

    def test_sync_failure_after_publish_reports_warning(self):
        real = os.fsync
        def sync(fd):
            if self.target.exists():
                raise OSError(errno.EIO, 'sync')
            real(fd)
        with patch('apps.native.files_folder_copy.os.fsync', side_effect=sync):
            self.assertFalse(self.copy())
        self.assertTrue((self.target / 'nested/scene.blend').exists())
        self.assertTrue(self.source.exists())

    def test_sync_each_staged_directory_once_before_publication(self):
        import stat
        for i in range(12):
            (self.source / 'nested' / f'texture{i}.txt').write_bytes(b'texture')
        real_sync = os.fsync
        before_publish = []
        after_publish = []

        def sync(fd):
            info = os.fstat(fd)
            path = Path(os.readlink(f'/proc/self/fd/{fd}'))
            event = ('directory' if stat.S_ISDIR(info.st_mode) else 'file', path.name)
            (after_publish if self.target.exists() else before_publish).append(event)
            real_sync(fd)

        with patch('apps.native.files_folder_copy.os.fsync', side_effect=sync):
            self.assertTrue(self.copy())
        self.assertEqual(before_publish, [('file', 'data')] * 14 +
                         [('directory', 'nested'), ('directory', 'empty'), ('directory', self.source.name)])
        self.assertEqual([kind for kind, _ in after_publish], ['directory', 'directory'])
        self.assertEqual(after_publish[-1][1], self.dest.name)
        self.assertEqual((self.target / 'nested/texture11.txt').read_bytes(), b'texture')

    def test_staged_directory_sync_failure_never_publishes(self):
        import stat
        real_sync = os.fsync
        def sync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                self.assertFalse(self.target.exists())
                raise OSError(errno.EIO, 'directory sync')
            real_sync(fd)
        with patch('apps.native.files_folder_copy.os.fsync', side_effect=sync):
            with self.assertRaises(OSError):
                self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertTrue((self.source / 'nested/scene.blend').exists())

    def test_cancel_during_directory_sync_stops_before_next_barrier(self):
        import stat
        real_sync = os.fsync
        directories = []

        def sync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                directories.append(os.readlink(f'/proc/self/fd/{fd}'))
                self.cancel.set()
            real_sync(fd)

        with patch('apps.native.files_folder_copy.os.fsync', side_effect=sync):
            with self.assertRaises(CopyCancelled):
                self.copy()
        self.assertEqual(len(directories), 1)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertTrue((self.source / 'nested/scene.blend').exists())
