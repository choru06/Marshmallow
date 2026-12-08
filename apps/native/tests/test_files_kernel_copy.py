"""Kernel copy acceleration must preserve transfer publication boundaries."""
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


@unittest.skipUnless(hasattr(os, 'copy_file_range'), 'kernel copy API unavailable')
class KernelCopyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source = root / 'asset.blend'
        self.dest = root / 'dest'
        self.dest.mkdir()
        self.target = self.dest / self.source.name
        self.cancel = Event()
        self.data = os.urandom(8 * CHUNK + 17)
        self.source.write_bytes(self.data)
        info = self.source.stat()
        if info.st_blocks * 512 < info.st_size:
            self.skipTest('source is not reported dense')
        self.expected = file_identity(info)

    def copy(self, progress=None):
        return copy_file(str(self.source), self.expected, str(self.dest),
                         directory_identity(self.dest.stat()), self.cancel, progress)

    @staticmethod
    def emulate(src, dst, count):
        return os.write(dst, os.read(src, min(count, CHUNK // 2)))

    def test_short_kernel_copies_and_progress(self):
        progress = CopyProgress(len(self.data))
        updates = []

        def report(done):
            progress.update(done)
            updates.append(done)
            self.assertFalse(self.target.exists())

        with patch('os.copy_file_range', side_effect=self.emulate) as kernel:
            self.assertTrue(self.copy(report))
        self.assertGreater(kernel.call_count, 1)
        self.assertTrue(all(0 < c.args[2] <= CHUNK for c in kernel.call_args_list))
        self.assertEqual(updates, sorted(updates))
        self.assertEqual(updates[-1], len(self.data))
        self.assertEqual(progress.percent, 99)
        self.assertEqual(self.target.read_bytes(), self.data)

    def test_fallback_after_partial_success_or_zero(self):
        for failure in (errno.EXDEV, errno.EOPNOTSUPP, errno.ENOSYS, errno.EINVAL, None):
            with self.subTest(failure=failure):
                calls = 0

                def transfer(src, dst, count):
                    nonlocal calls
                    calls += 1
                    if calls == 1:
                        return self.emulate(src, dst, count)
                    if failure is None:
                        return 0
                    raise OSError(failure, 'unsupported kernel copy')

                progress = CopyProgress(len(self.data))
                with patch('os.copy_file_range', side_effect=transfer):
                    self.assertTrue(self.copy(progress.update))
                self.assertEqual(calls, 2)
                self.assertEqual(self.target.read_bytes(), self.data)
                self.assertEqual(progress.percent, 99)
                self.target.unlink()

    def test_hard_error_does_not_fallback_or_publish(self):
        with patch('os.copy_file_range', side_effect=OSError(errno.ENOSPC, 'full')) as kernel:
            with self.assertRaises(OSError) as error:
                self.copy()
        self.assertEqual(error.exception.errno, errno.ENOSPC)
        kernel.assert_called_once()
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), self.data)

    def test_cancel_and_source_change_reject_publication(self):
        with patch('os.copy_file_range', side_effect=self.emulate) as kernel:
            with self.assertRaises(CopyCancelled):
                self.copy(lambda _: self.cancel.set())
        kernel.assert_called_once()
        self.assertEqual(list(self.dest.iterdir()), [])
        self.cancel.clear()

        def change(_):
            with self.source.open('r+b') as file:
                file.write(b'changed')

        with patch('os.copy_file_range', side_effect=self.emulate):
            with self.assertRaises(ValueError):
                self.copy(change)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_small_file_keeps_streaming_path(self):
        self.source.write_bytes(b'ordinary file')
        self.expected = file_identity(self.source.stat())
        with patch('os.copy_file_range', side_effect=AssertionError('small file')) as kernel:
            self.assertTrue(self.copy())
        kernel.assert_not_called()
        self.assertEqual(self.target.read_bytes(), b'ordinary file')

    def test_sparse_file_keeps_extent_path(self):
        with self.source.open('wb') as file:
            file.seek(9 * CHUNK)
            file.write(b'last')
        info = self.source.stat()
        if info.st_blocks * 512 >= info.st_size:
            self.skipTest('filesystem does not report sparse allocation')
        self.expected = file_identity(info)
        with patch('os.copy_file_range', side_effect=AssertionError('sparse file')) as kernel:
            self.assertTrue(self.copy())
        kernel.assert_not_called()
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())

    def test_actual_kernel_or_supported_fallback(self):
        with patch('os.copy_file_range', wraps=os.copy_file_range) as kernel:
            self.assertTrue(self.copy())
        self.assertGreater(kernel.call_count, 0)
        self.assertEqual(self.target.read_bytes(), self.data)
        self.assertEqual(self.source.read_bytes(), self.data)
