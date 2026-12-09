import errno
import os
import stat
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_copy import copy_file, CopyCancelled
from apps.native.files_move import move_file, _rename_noreplace
from apps.native.files_mutations import entry_identity, directory_identity
from apps.native.files_preview import file_identity
from apps.native.files_progress import CopyProgress


class TransferTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.parent = self.root / 'source'
        self.parent.mkdir()
        self.dest = self.root / 'dest'
        self.dest.mkdir()
        self.source = self.parent / '한글.blend'
        self.source.write_bytes(b'a' * 1500000)
        self.source.chmod(0o640)
        self.target = self.dest / self.source.name
        self.expected = entry_identity(self.source.stat())
        self.parent_id = directory_identity(self.parent.stat())
        self.dest_id = directory_identity(self.dest.stat())
        self.cancel = Event()

    def move(self):
        return move_file(str(self.source), self.expected, self.parent_id,
                         str(self.dest), self.dest_id, self.cancel)

    def test_move_preserves_inode_and_mode(self):
        before = self.source.stat()
        self.assertTrue(self.move())
        self.assertFalse(self.source.exists())
        after = self.target.stat()
        self.assertEqual((before.st_ino, before.st_mode, before.st_mtime_ns),
                         (after.st_ino, after.st_mode, after.st_mtime_ns))
        self.assertEqual(self.target.read_bytes(), b'a' * 1500000)

    def test_move_collision_never_replaces(self):
        self.target.write_text('existing')
        with self.assertRaises(FileExistsError):
            self.move()
        self.assertEqual(self.target.read_text(), 'existing')
        self.target.unlink()
        self.target.symlink_to(self.root / 'missing')
        with self.assertRaises(FileExistsError):
            self.move()
        self.assertTrue(self.target.is_symlink())
        self.assertTrue(self.source.exists())

    def test_cancel_stale_and_cross_device(self):
        self.cancel.set()
        with self.assertRaises(CopyCancelled):
            self.move()
        self.cancel.clear()
        with patch('apps.native.files_move._rename_noreplace', side_effect=OSError(errno.EXDEV, 'unsupported')):
            with self.assertRaises(OSError) as caught:
                self.move()
        self.assertEqual(caught.exception.errno, errno.EXDEV)
        self.source.write_text('changed')
        with self.assertRaises(ValueError):
            self.move()
        self.assertEqual(self.source.read_text(), 'changed')
        self.assertFalse(self.target.exists())

    def test_replaced_directory_and_special_file(self):
        self.dest.rename(self.root / 'old')
        self.dest.mkdir()
        with self.assertRaises(ValueError):
            self.move()
        self.dest_id = directory_identity(self.dest.stat())
        self.source.unlink()
        os.mkfifo(self.source)
        self.expected = entry_identity(self.source.lstat())
        with self.assertRaises(ValueError):
            self.move()
        self.assertFalse(self.target.exists())

    def test_move_commit_race_and_sync_warning(self):
        def collision(*args):
            self.target.write_text('race')
            return _rename_noreplace(*args)
        with patch('apps.native.files_move._rename_noreplace', side_effect=collision):
            with self.assertRaises(FileExistsError):
                self.move()
        self.assertEqual(self.target.read_text(), 'race')
        self.target.unlink()
        with patch('apps.native.files_move.os.fsync', side_effect=OSError(errno.EIO, 'sync')):
            self.assertFalse(self.move())
        self.assertFalse(self.source.exists())
        self.assertEqual(self.target.read_bytes(), b'a' * 1500000)

    def test_copy_reports_bytes_without_premature_completion(self):
        progress = CopyProgress(self.source.stat().st_size)
        percentages = []
        def update(done):
            progress.update(done)
            percentages.append(progress.percent)
        self.assertTrue(copy_file(str(self.source), file_identity(self.source.stat()),
                                  str(self.dest), self.dest_id, self.cancel, update))
        self.assertGreater(len(percentages), 1)
        self.assertEqual(percentages, sorted(percentages))
        self.assertEqual(percentages[-1], 99)
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())

    def test_empty_progress_and_cancel_during_copy(self):
        self.assertEqual(CopyProgress(0).percent, 0)
        progress = CopyProgress(self.source.stat().st_size)
        def stop(done):
            progress.update(done)
            self.cancel.set()
        with self.assertRaises(CopyCancelled):
            copy_file(str(self.source), file_identity(self.source.stat()), str(self.dest),
                      self.dest_id, self.cancel, stop)
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertTrue(self.source.exists())

    def copy_at_final_check(self, change):
        from apps.native import files_copy
        sync = os.fsync
        check = files_copy.check_cancel
        ready = False

        def synced(fd):
            nonlocal ready
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                ready = True

        def checked(cancel):
            nonlocal ready
            if ready:
                ready = False
                change()
            check(cancel)

        with patch.object(files_copy.os, 'fsync', side_effect=synced), \
                patch.object(files_copy, 'check_cancel', side_effect=checked):
            return copy_file(str(self.source), file_identity(self.source.stat()),
                             str(self.dest), self.dest_id, self.cancel)

    def test_copy_source_replaced_at_final_check_is_not_published(self):
        def replace():
            self.source.rename(self.parent / 'retired')
            self.source.write_bytes(b'foreign')
        with self.assertRaises(ValueError):
            self.copy_at_final_check(replace)
        self.assertEqual(self.source.read_bytes(), b'foreign')
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_copy_destination_replaced_at_final_check_is_not_published(self):
        retired = self.root / 'retired'
        def replace():
            self.dest.rename(retired)
            self.dest.mkdir()
        with self.assertRaises(ValueError):
            self.copy_at_final_check(replace)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(list(retired.iterdir()), [])


class ParentCheckedCopyTests(unittest.TestCase):
    setUp = TransferTests.setUp
    def checked_copy(self, **kwargs):
        return copy_file(str(self.source), file_identity(self.source.stat()),
                         str(self.dest), self.dest_id, self.cancel,
                         source_directory=self.parent_id, **kwargs)

    def test_checked_copy_reports_progress_and_preserves_source(self):
        updates = []
        self.assertTrue(self.checked_copy(progress=updates.append))
        self.assertEqual(updates[-1], 1500000)
        self.assertEqual(updates, sorted(updates))
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)

    def test_checked_copy_checks_parent_identity_even_when_file_is_unchanged(self):
        self.parent.rename(self.root / 'old')
        self.parent.mkdir()
        (self.root / 'old' / self.source.name).rename(self.source)
        with self.assertRaises(ValueError):
            self.checked_copy()
        self.assertTrue(self.source.exists())
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_checked_copy_cancelled_before_and_during_copy(self):
        self.cancel.set()
        with self.assertRaises(CopyCancelled):
            self.checked_copy()
        self.cancel.clear()
        def report(done):
            if done:
                self.cancel.set()
        with self.assertRaises(CopyCancelled):
            self.checked_copy(progress=report)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertTrue(self.source.exists())

    def test_checked_copy_collision_preserves_entries(self):
        self.target.symlink_to(self.root / 'missing')
        with self.assertRaises(FileExistsError):
            self.checked_copy()
        self.assertTrue(self.target.is_symlink())
        self.assertTrue(self.source.exists())

    def test_checked_empty_copy_and_sync_warning(self):
        self.source.write_bytes(b'')
        with patch('apps.native.files_copy.os.fsync', side_effect=OSError(errno.EIO, 'sync')):
            # Data sync failure is pre-publication, never a warning result.
            with self.assertRaises(OSError):
                self.checked_copy()
        self.assertFalse(self.target.exists())
        sync = os.fsync
        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(errno.EIO, 'sync')
            sync(fd)
        with patch('apps.native.files_copy.os.fsync', side_effect=fail_directory):
            self.assertFalse(self.checked_copy())
        self.assertEqual(self.target.read_bytes(), b'')
