"""Move cancellation remains effective until the exclusive rename boundary."""
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from apps.native import files_move as move
from apps.native.files_copy import CopyCancelled
from apps.native.files_mutations import directory_identity, entry_identity


class MoveLateCancelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / 'source'
        self.dst = self.root / 'destination'
        self.src.mkdir()
        self.dst.mkdir()
        self.file = self.src / 'project.blend'
        self.file.write_bytes(b'project')
        self.expected = entry_identity(self.file.stat())
        self.src_id = directory_identity(self.src.stat())
        self.dst_id = directory_identity(self.dst.stat())
        self.cancel = Event()

    def run_move(self):
        return move.move_file(str(self.file), self.expected, self.src_id,
                              str(self.dst), self.dst_id, self.cancel)

    def test_cancel_during_final_path_check_keeps_source(self):
        real_lstat = os.lstat

        def retire(path, *args, **kwargs):
            info = real_lstat(path, *args, **kwargs)
            if path == str(self.dst):
                self.cancel.set()
            return info

        with patch.object(os, 'lstat', side_effect=retire):
            with self.assertRaises(CopyCancelled):
                self.run_move()
        self.assertEqual(self.file.read_bytes(), b'project')
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_cancel_during_rename_preparation_keeps_source(self):
        real_cdll = move.ctypes.CDLL

        def retire(*args, **kwargs):
            library = real_cdll(*args, **kwargs)
            self.cancel.set()
            return library

        with patch.object(move.ctypes, 'CDLL', side_effect=retire):
            with self.assertRaises(CopyCancelled):
                self.run_move()
        self.assertEqual(self.file.read_bytes(), b'project')
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_cancel_during_post_commit_sync_reports_completed_move(self):
        real_sync = os.fsync

        def retire(fd):
            real_sync(fd)
            self.cancel.set()

        with patch.object(os, 'fsync', side_effect=retire):
            self.assertTrue(self.run_move())
        self.assertFalse(self.file.exists())
        self.assertEqual((self.dst / self.file.name).read_bytes(), b'project')
