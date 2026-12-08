import errno
import os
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
