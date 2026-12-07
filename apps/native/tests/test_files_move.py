import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_copy import CopyCancelled, CopyControl, copy_identity, directory_identity
from apps.native.files_move import move_file, _rename_noreplace


class MoveTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.parent = self.root / 'source'
        self.parent.mkdir()
        self.source = self.parent / '한글.blend'
        self.source.write_bytes(b'model')
        self.source.chmod(0o640)
        self.dest = self.root / 'target'
        self.dest.mkdir()
        self.target = self.dest / self.source.name
        self.expected = copy_identity(self.source.stat())
        self.source_dir = directory_identity(self.parent.stat())
        self.dest_dir = directory_identity(self.dest.stat())
        self.control = CopyControl()

    def move(self):
        return move_file(str(self.source), self.expected, self.source_dir,
                         str(self.dest), self.dest_dir, self.control)

    def test_rename_preserves_inode_contents_and_mode(self):
        before = self.source.stat()
        self.assertEqual(self.move(), 'published')
        self.assertFalse(self.source.exists())
        self.assertEqual(self.target.read_bytes(), b'model')
        after = self.target.stat()
        self.assertEqual((before.st_ino, before.st_mode, before.st_mtime_ns),
                         (after.st_ino, after.st_mode, after.st_mtime_ns))

    def test_existing_file_directory_and_dangling_link_preserved(self):
        self.target.write_text('existing')
        with self.assertRaises(FileExistsError):
            self.move()
        self.assertEqual(self.target.read_text(), 'existing')
        self.target.unlink()
        self.target.mkdir()
        with self.assertRaises(FileExistsError):
            self.move()
        self.target.rmdir()
        self.target.symlink_to(self.root / 'missing')
        with self.assertRaises(FileExistsError):
            self.move()
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(self.source.read_bytes(), b'model')

    def test_same_directory_and_cancel(self):
        with self.assertRaises(FileExistsError):
            move_file(str(self.source), self.expected, self.source_dir,
                      str(self.parent), self.source_dir, self.control)
        self.control.cancelled.set()
        with self.assertRaises(CopyCancelled):
            self.move()
        self.assertTrue(self.source.exists())
        self.assertFalse(self.target.exists())

    def test_changed_source_and_special_file(self):
        self.source.write_text('changed')
        with self.assertRaises(ValueError):
            self.move()
        self.source.unlink()
        self.source.symlink_to(self.root / 'missing')
        self.expected = copy_identity(self.source.lstat())
        with self.assertRaises(ValueError):
            self.move()
        self.source.unlink()
        os.mkfifo(self.source)
        self.expected = copy_identity(self.source.lstat())
        with self.assertRaises(ValueError):
            self.move()
        self.assertFalse(self.target.exists())

    def test_replaced_source_or_destination_directory(self):
        self.parent.rename(self.root / 'old-source')
        self.parent.mkdir()
        self.source.write_bytes(b'new')
        with self.assertRaises(ValueError):
            self.move()
        self.source.unlink()
        self.parent.rmdir()
        (self.root / 'old-source').rename(self.parent)
        self.expected = copy_identity(self.source.stat())
        self.dest.rename(self.root / 'old-target')
        self.dest.mkdir()
        with self.assertRaises(ValueError):
            self.move()
        self.assertEqual(self.source.read_bytes(), b'model')
        self.assertFalse(self.target.exists())

    def test_cross_device_and_unsupported_no_fallback(self):
        for code in (errno.EXDEV, errno.ENOSYS, errno.EOPNOTSUPP):
            with patch('apps.native.files_move._rename_noreplace', side_effect=OSError(code, 'unsupported')):
                with self.assertRaises(OSError) as error:
                    self.move()
            self.assertEqual(error.exception.errno, code)
            self.assertTrue(self.source.exists())
            self.assertFalse(self.target.exists())

    def test_target_appears_immediately_before_commit(self):
        def race(*args):
            self.target.write_text('racer')
            return _rename_noreplace(*args)
        with patch('apps.native.files_move._rename_noreplace', side_effect=race):
            with self.assertRaises(FileExistsError):
                self.move()
        self.assertEqual(self.target.read_text(), 'racer')
        self.assertEqual(self.source.read_bytes(), b'model')

    def test_sync_error_after_commit_is_not_failure(self):
        with patch('apps.native.files_move.os.fsync', side_effect=OSError('sync')) as sync:
            self.assertEqual(self.move(), 'published-unsynced')
            self.assertEqual(sync.call_count, 2)
        self.assertFalse(self.source.exists())
        self.assertEqual(self.target.read_bytes(), b'model')
