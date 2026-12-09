"""Streaming copy uses one bounded read buffer without changing payload semantics."""
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native import files_copy as copy


class CopyBufferTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name)/'source'
        self.dst = Path(tmp.name)/'destination'
        self.payload = os.urandom(3*copy.CHUNK+123)
        self.src.write_bytes(self.payload)
        self.cancel = threading.Event()

    def transfer(self, progress=None, offset=0, end=None):
        with self.src.open('rb', buffering=0) as src, self.dst.open('w+b', buffering=0) as dst:
            src.seek(offset)
            dst.seek(offset)
            return copy._copy_range(src.fileno(), dst.fileno(), offset,
                                    len(self.payload) if end is None else end, self.cancel, progress)

    def test_reuses_single_buffer_and_preserves_offsets(self):
        readv = os.readv
        objects, sizes = [], []
        def read(fd, buffers):
            objects.append(buffers[0].obj)
            sizes.append(len(buffers[0]))
            return readv(fd, buffers)
        progress = []
        offset, end = 37, len(self.payload)-19
        with patch.object(os, 'readv', side_effect=read):
            self.assertEqual(self.transfer(progress.append, offset, end), end)
        self.assertEqual(self.dst.read_bytes()[offset:], self.payload[offset:end])
        self.assertEqual(len(objects), 4)
        self.assertTrue(all(obj is objects[0] for obj in objects))
        self.assertTrue(all(0 < n <= copy.CHUNK for n in sizes))
        self.assertEqual(progress[-1], end)
        self.assertEqual(progress, sorted(progress))

    def test_partial_reads_writes(self):
        readv, write = os.readv, os.write
        def read(fd, buffers):
            return readv(fd, (buffers[0][:min(len(buffers[0]),17777)],))
        def short(fd, data):
            return write(fd, data[:min(len(data),12345)])
        progress = []
        with patch.object(os, 'readv', side_effect=read), patch.object(os, 'write', side_effect=short):
            self.assertEqual(self.transfer(progress.append), len(self.payload))
        self.assertEqual(self.dst.read_bytes(), self.payload)
        self.assertEqual(progress[-1], len(self.payload))
        self.assertEqual(progress, sorted(progress))

    def test_cancel_and_short_eof(self):
        def stop(done):
            self.cancel.set()
        with self.assertRaises(copy.CopyCancelled):
            self.transfer(stop)
        self.assertEqual(self.dst.stat().st_size, copy.CHUNK)
        self.cancel.clear()
        with self.assertRaisesRegex(ValueError, 'shortened'):
            self.transfer(end=len(self.payload)+1)

    def test_small_and_empty_use_no_readv(self):
        with patch.object(os, 'readv', side_effect=AssertionError('unexpected buffer')):
            self.assertEqual(self.transfer(end=0), 0)
            self.assertEqual(self.transfer(end=42), 42)
        self.assertEqual(self.dst.read_bytes(), self.payload[:42])

    def test_zero_write_raises(self):
        with patch.object(os, 'write', return_value=0):
            with self.assertRaisesRegex(OSError, 'short write'):
                self.transfer()


if __name__ == '__main__':
    unittest.main()
