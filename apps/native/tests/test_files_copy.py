import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_copy import CHUNK, CopyCancelled, CopyControl, copy_file, copy_identity, directory_identity


class CopyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / '한글.blend'
        self.source.write_bytes(b'a' * (CHUNK + 7))
        self.dest = self.root / 'dest'
        self.dest.mkdir()
        self.expected = copy_identity(self.source.stat())
        self.directory = directory_identity(self.dest.stat())
        self.control = CopyControl()

    def copy(self):
        return copy_file(str(self.source), self.expected, str(self.dest), self.directory, self.control)

    def test_exact_bytes_progress_and_permissions(self):
        self.assertEqual(self.copy(), 'published')
        target = self.dest / self.source.name
        self.assertEqual(target.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.control.done, CHUNK + 7)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.dest.iterdir()), [target])

    def test_collision_never_overwrites(self):
        target = self.dest / self.source.name
        target.write_text('existing')
        with self.assertRaises(FileExistsError):
            self.copy()
        self.assertEqual(target.read_text(), 'existing')
        target.unlink()
        target.symlink_to(self.root / 'missing')
        with self.assertRaises(FileExistsError):
            self.copy()
        self.assertTrue(target.is_symlink())

    def test_cancel_during_copy_leaves_no_target(self):
        original = self.control.update
        def stop(done):
            original(done)
            self.control.cancelled.set()
        with patch.object(self.control, 'update', side_effect=stop):
            with self.assertRaises(CopyCancelled):
                self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.source.stat().st_size, CHUNK + 7)

    def test_stale_source_and_directory(self):
        self.source.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.copy()
        self.dest.rename(self.root / 'old')
        self.dest.mkdir()
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_links_and_special_files_not_read(self):
        self.source.unlink()
        self.source.symlink_to(self.root / 'missing')
        self.expected = copy_identity(self.source.lstat())
        with self.assertRaises(ValueError):
            self.copy()
        self.source.unlink()
        os.mkfifo(self.source)
        self.expected = copy_identity(self.source.lstat())
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_publication_race_and_write_failure(self):
        target = self.dest / self.source.name
        real_link = os.link
        def collision(*args, **kwargs):
            target.write_text('racer')
            return real_link(*args, **kwargs)
        with patch('apps.native.files_copy.os.link', side_effect=collision):
            with self.assertRaises(FileExistsError):
                self.copy()
        self.assertEqual(target.read_text(), 'racer')
        target.unlink()
        with patch('apps.native.files_copy.os.write', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_changed_destination_before_publication_is_rejected(self):
        moved = self.root / 'old'
        original = os.fsync
        def sync(fd):
            original(fd)
            self.dest.rename(moved)
            self.dest.mkdir()
        with patch('apps.native.files_copy.os.fsync', side_effect=sync):
            with self.assertRaisesRegex(ValueError, 'source or destination changed'):
                self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(list(moved.iterdir()), [])

    def test_directory_sync_failure_after_publish(self):
        real_sync = os.fsync
        def sync(fd):
            if directory_identity(os.fstat(fd)) == self.directory:
                raise OSError('sync failed')
            real_sync(fd)
        with patch('apps.native.files_copy.os.fsync', side_effect=sync):
            self.assertEqual(self.copy(), 'published-unsynced')
        self.assertEqual((self.dest / self.source.name).read_bytes(), self.source.read_bytes())

    def test_empty_file(self):
        self.source.write_bytes(b'')
        self.expected = copy_identity(self.source.stat())
        self.assertEqual(self.copy(), 'published')
        self.assertEqual((self.dest / self.source.name).stat().st_size, 0)
        self.assertEqual(self.control.done, 0)
