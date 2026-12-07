from pathlib import Path
import tempfile
import unittest
from threading import Event

from apps.native.files_transfer import copy_file, identity, directory_identity, CopyCancelled


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.left = self.root / 'left'
        self.right = self.root / 'right'
        self.left.mkdir()
        self.right.mkdir()
        self.source = self.left / '한글.bin'
        self.source.write_bytes(b'\x00\x01contents')
        self.expected = identity(self.source.stat())
        self.src_dir = directory_identity(self.left.stat())
        self.dst_dir = directory_identity(self.right.stat())
        self.target = self.right / self.source.name

    def copy(self):
        return copy_file(self.source, self.expected, self.src_dir, self.right, self.dst_dir)

    def test_copy_and_collision(self):
        self.assertTrue(self.copy())
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        self.target.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            self.copy()
        self.assertEqual(self.target.read_bytes(), b'existing')
        self.assertEqual(list(self.right.iterdir()), [self.target])

    def test_stale_source(self):
        self.source.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(list(self.right.iterdir()), [])

    def test_replaced_source_and_destination(self):
        self.source.unlink()
        self.source.symlink_to(self.root / 'missing')
        with self.assertRaises(ValueError):
            self.copy()
        self.right.rename(self.root / 'old')
        self.right.mkdir()
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(list(self.right.iterdir()), [])

    def test_destination_symlink_preserved(self):
        self.target.symlink_to(self.source)
        with self.assertRaises(FileExistsError):
            self.copy()
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(self.source.read_bytes(), b'\x00\x01contents')

    def test_same_directory_rejected(self):
        with self.assertRaises(ValueError):
            copy_file(self.source, self.expected, self.src_dir, self.left, self.src_dir)

    def test_cancel_before_publication(self):
        cancel = Event()
        progress = []

        def report(done, total):
            progress.append((done, total))
            if done:
                cancel.set()

        with self.assertRaises(CopyCancelled):
            copy_file(self.source, self.expected, self.src_dir, self.right, self.dst_dir,
                      progress=report, cancelled=cancel.is_set)
        self.assertEqual(progress, [(0, 10), (10, 10)])
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.right.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), b'\x00\x01contents')
