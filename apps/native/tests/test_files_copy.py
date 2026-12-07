import errno
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_copy import copy_file, directory_identity, CopyCancelled
from apps.native.files_preview import file_identity


class CopyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / 'dest'
        self.dest.mkdir()
        self.src = self.root / '한글 # %.blend'
        self.data = b'abc' * 500000
        self.src.write_bytes(self.data)
        self.expected = file_identity(self.src.lstat())
        self.dest_id = directory_identity(self.dest.lstat())
        self.cancel = Event()

    def copy(self):
        copy_file(str(self.src), self.expected, str(self.dest), self.dest_id, self.cancel)

    def test_copy_preserves_content_and_source(self):
        self.copy()
        self.assertEqual((self.dest / self.src.name).read_bytes(), self.data)
        self.assertEqual(self.src.read_bytes(), self.data)
        self.assertEqual(list(self.dest.iterdir()), [self.dest / self.src.name])

    def test_collision_preserves_existing_file_folder_and_link(self):
        target = self.dest / self.src.name
        target.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            self.copy()
        self.assertEqual(target.read_bytes(), b'existing')
        target.unlink()
        target.mkdir()
        with self.assertRaises(FileExistsError):
            self.copy()
        target.rmdir()
        target.symlink_to(self.root / 'missing')
        with self.assertRaises(FileExistsError):
            self.copy()
        self.assertTrue(target.is_symlink())
        self.assertEqual(list(self.dest.iterdir()), [target])
        self.assertEqual(self.src.read_bytes(), self.data)

    def test_cancel_before_and_during_copy(self):
        self.cancel.set()
        with self.assertRaises(CopyCancelled):
            self.copy()
        self.cancel.clear()
        read = os.read
        def interrupt(fd, count):
            data = read(fd, count)
            self.cancel.set()
            return data
        with patch('apps.native.files_copy.os.read', side_effect=interrupt):
            with self.assertRaises(CopyCancelled):
                self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.src.read_bytes(), self.data)

    def test_changed_source_and_destination_are_rejected(self):
        self.src.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.copy()
        self.expected = file_identity(self.src.lstat())
        self.dest.rename(self.root / 'old')
        self.dest.mkdir()
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(list((self.root / 'old').iterdir()), [])

    def test_write_failure_cleans_partial_copy(self):
        with patch('apps.native.files_copy.os.write', side_effect=OSError(errno.ENOSPC, 'full')):
            with self.assertRaises(OSError) as caught:
                self.copy()
        self.assertEqual(caught.exception.errno, errno.ENOSPC)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.src.read_bytes(), self.data)

    def test_source_symlink_and_fifo_are_rejected(self):
        self.src.unlink()
        self.src.symlink_to(self.root / 'missing')
        self.expected = file_identity(self.src.lstat())
        with self.assertRaises(ValueError):
            self.copy()
        self.src.unlink()
        os.mkfifo(self.src)
        self.expected = file_identity(self.src.lstat())
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_collision_at_publication_and_change_during_read(self):
        target = self.dest / self.src.name
        link = os.link
        def collide(*args, **kwargs):
            target.write_bytes(b'late collision')
            return link(*args, **kwargs)
        with patch('apps.native.files_copy.os.link', side_effect=collide):
            with self.assertRaises(FileExistsError):
                self.copy()
        self.assertEqual(target.read_bytes(), b'late collision')
        target.unlink()
        read = os.read
        def change(fd, count):
            data = read(fd, count)
            self.src.write_bytes(b'new contents')
            return data
        with patch('apps.native.files_copy.os.read', side_effect=change):
            with self.assertRaises(ValueError):
                self.copy()
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.src.read_bytes(), b'new contents')
