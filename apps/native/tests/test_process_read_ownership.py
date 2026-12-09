"""Proc reads own the descriptor even when Python buffering fails."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import process_stop as core


class ProcReadOwnershipTests(unittest.TestCase):
    def test_normal_and_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'status'
            path.write_bytes(b'hello\xff')
            directory = os.open(tmp, os.O_DIRECTORY)
            try:
                self.assertEqual(core._bounded_read(directory, 'status', 6), 'hello�')
                with self.assertRaisesRegex(ValueError, 'oversized'):
                    core._bounded_read(directory, 'status', 5)
                path.write_bytes(b'')
                self.assertEqual(core._bounded_read(directory, 'status', 6), '')
                path.unlink()
                path.symlink_to('/dev/null')
                with self.assertRaises(OSError):
                    core._bounded_read(directory, 'status', 6)
            finally:
                os.close(directory)

    def test_wrapper_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'status').write_bytes(b'fixture')
            directory = os.open(tmp, os.O_DIRECTORY)
            try:
                for error in (OSError('failed'), RuntimeError('failed')):
                    with self.subTest(error=error):
                        opened = []
                        real = os.open

                        def observe(*args, **kwargs):
                            fd = real(*args, **kwargs)
                            opened.append(fd)
                            return fd

                        try:
                            with patch.object(os, 'open', side_effect=observe), \
                                 patch.object(os, 'fdopen', side_effect=error):
                                with self.assertRaisesRegex(type(error), 'failed'):
                                    core._bounded_read(directory, 'status', 32)
                            self.assertEqual(len(opened), 1)
                            with self.assertRaises(OSError):
                                os.fstat(opened[0])
                        finally:
                            for fd in opened:
                                try:
                                    os.close(fd)
                                except OSError:
                                    pass
            finally:
                os.close(directory)

    def test_real_proc(self):
        directory = os.open('/proc/self', os.O_DIRECTORY)
        try:
            self.assertIn('Uid:', core._bounded_read(directory, 'status', 32768))
            self.assertIn(str(os.getpid()), core._bounded_read(directory, 'stat', 8192))
        finally:
            os.close(directory)
