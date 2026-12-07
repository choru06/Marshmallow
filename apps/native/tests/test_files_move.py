import errno
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native.files_transfer import move_file, identity, directory_identity, MoveUnsupported


class MoveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.left = self.root / 'left'
        self.right = self.root / 'right'
        self.left.mkdir()
        self.right.mkdir()
        self.source = self.left / '한글.blend'
        self.source.write_bytes(b'asset data')
        self.expected = identity(self.source.stat())
        self.src = directory_identity(self.left.stat())
        self.dst = directory_identity(self.right.stat())
        self.target = self.right / self.source.name

    def move(self):
        return move_file(self.source, self.expected, self.src, self.right, self.dst)

    def test_move_preserves_inode_and_content(self):
        self.assertTrue(self.move())
        self.assertFalse(self.source.exists())
        self.assertEqual(self.target.read_bytes(), b'asset data')
        self.assertEqual(self.target.stat().st_ino, self.expected[1])

    def test_collision_keeps_both(self):
        self.target.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            self.move()
        self.assertEqual(self.target.read_bytes(), b'existing')
        self.assertEqual(self.source.read_bytes(), b'asset data')

    def test_stale_source_rejected(self):
        self.source.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.move()
        self.assertEqual(self.source.read_bytes(), b'changed')
        self.assertFalse(self.target.exists())

    def test_symlink_collision_keeps_both(self):
        self.target.symlink_to(self.root / 'missing')
        with self.assertRaises(FileExistsError):
            self.move()
        self.assertTrue(self.target.is_symlink())
        self.assertTrue(self.source.exists())

    def test_replaced_destination_rejected(self):
        self.right.rename(self.root / 'old')
        self.right.mkdir()
        with self.assertRaises(ValueError):
            self.move()
        self.assertTrue(self.source.exists())
        self.assertFalse(self.target.exists())

    def test_unsupported_rename_never_falls_back(self):
        with patch('apps.native.files_transfer._rename_new', side_effect=MoveUnsupported('unsupported')):
            with self.assertRaises(MoveUnsupported):
                self.move()
        self.assertTrue(self.source.exists())
        self.assertFalse(self.target.exists())

    def test_sync_failure_is_published(self):
        with patch('apps.native.files_transfer.os.fsync', side_effect=OSError(errno.EIO, 'sync')):
            self.assertFalse(self.move())
        self.assertFalse(self.source.exists())
        self.assertEqual(self.target.read_bytes(), b'asset data')
