"""Sparse copies preserve logical bytes and existing publication boundaries."""
import errno
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_copy import CHUNK, CopyCancelled, copy_file
from apps.native.files_mutations import directory_identity
from apps.native.files_preview import file_identity
from apps.native.files_progress import CopyProgress


class SparseCopyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'cache.blend'
        self.dest = self.root / 'dest'
        self.dest.mkdir()
        self.target = self.dest / self.source.name
        self.cancel = Event()

    def sparse(self, *, empty=False):
        with self.source.open('wb') as file:
            if not empty:
                file.seek(CHUNK + 13)
                file.write(b'first')
                file.seek(3 * CHUNK + 17)
                file.write(b'second')
            file.truncate(5 * CHUNK)
        info = self.source.stat()
        if info.st_blocks * 512 >= info.st_size:
            self.skipTest('filesystem does not support sparse files')
        with self.source.open('rb') as file:
            try:
                hole = os.lseek(file.fileno(), 0, os.SEEK_HOLE)
            except (AttributeError, OSError):
                self.skipTest('filesystem does not report holes')
        if hole != 0:
            self.skipTest('filesystem reports leading hole as data')
        return file_identity(info)

    def copy(self, expected, progress=None):
        return copy_file(str(self.source), expected, str(self.dest),
                         directory_identity(self.dest.stat()), self.cancel, progress)

    def test_sparse_leading_middle_and_trailing_holes(self):
        expected = self.sparse()
        progress = CopyProgress(expected[2])
        updates = []

        def report(done):
            progress.update(done)
            updates.append(done)

        real_read, real_write = os.read, os.write
        with patch('os.read', wraps=real_read) as read, patch('os.write', wraps=real_write) as write:
            self.assertTrue(self.copy(expected, report))
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.target.stat().st_size, expected[2])
        self.assertLess(sum(call.args[1] for call in read.call_args_list), CHUNK)
        self.assertLess(sum(len(call.args[1]) for call in write.call_args_list), CHUNK)
        self.assertEqual(updates, sorted(updates))
        self.assertEqual(updates[-1], expected[2])
        self.assertEqual(progress.percent, 99)

    def test_all_hole_file_keeps_logical_size_without_payload_reads(self):
        expected = self.sparse(empty=True)
        with patch('os.read', wraps=os.read) as read, patch('os.write', wraps=os.write) as write:
            self.assertTrue(self.copy(expected))
        self.assertEqual(self.target.stat().st_size, expected[2])
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())
        self.assertEqual(sum(call.args[1] for call in read.call_args_list), 1)
        write.assert_not_called()

    def test_extent_fallback_after_first_data_range(self):
        expected = self.sparse()
        seek = os.lseek
        queries = 0

        def unsupported(fd, offset, whence):
            nonlocal queries
            if whence == os.SEEK_HOLE:
                queries += 1
                if queries == 2:
                    raise OSError(errno.EINVAL, 'extent queries unsupported')
            return seek(fd, offset, whence)

        updates = []
        with patch('os.lseek', side_effect=unsupported):
            self.assertTrue(self.copy(expected, updates.append))
        self.assertEqual(queries, 2)
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())
        self.assertEqual(updates, sorted(updates))
        self.assertEqual(updates[-1], expected[2])

    def test_cancel_while_skipping_hole_never_publishes(self):
        expected = self.sparse(empty=True)
        updates = []

        def cancel(done):
            updates.append(done)
            self.cancel.set()

        with self.assertRaises(CopyCancelled):
            self.copy(expected, cancel)
        self.assertEqual(updates, [expected[2]])
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(file_identity(self.source.stat()), expected)

    def test_source_modified_during_hole_is_rejected(self):
        self.sparse(empty=True)
        os.utime(self.source, (1, 1))
        before = self.source.stat()
        expected = file_identity(before)

        def modify(_):
            with self.source.open('r+b') as file:
                file.write(b'changed')
            after = self.source.stat()
            self.assertTrue(os.path.samestat(before, after))
            self.assertEqual(after.st_size, before.st_size)
            self.assertNotEqual(after.st_mtime_ns, before.st_mtime_ns)

        with self.assertRaises(ValueError):
            self.copy(expected, modify)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.source.read_bytes()[:7], b'changed')
