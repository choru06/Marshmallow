#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""App Lab bounded reads with real files and deterministic concurrent edits."""
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.lab.file_io import read_regular


class LabFileReadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'state.json'
        self.path.write_bytes(b'{"name":"AAAA"}')
        # A known old mtime makes the real write distinguishable even on a
        # filesystem with coarse timestamps.
        os.utime(self.path, ns=(1_000_000_000, 1_000_000_000))

    @contextmanager
    def edit_during_read(self, edit, *, split=False):
        original = os.fdopen
        descriptors = []

        @contextmanager
        def open_stream(fd, *args, **kwargs):
            descriptors.append(fd)
            with original(fd, *args, buffering=0, **kwargs) as stream:
                def read(size):
                    if split:
                        head = stream.read(11)
                        edit()
                        return head + stream.read(size - len(head))
                    data = stream.read(size)
                    edit()
                    return data
                proxy = Mock(wraps=stream)
                proxy.read.side_effect = read
                yield proxy

        with patch('apps.lab.file_io.os.fdopen', side_effect=open_stream):
            yield
        self.assertEqual(len(descriptors), 1)
        with self.assertRaises(OSError):
            os.fstat(descriptors[0])

    def test_same_size_edit_during_read_is_rejected(self):
        with self.edit_during_read(lambda: self.path.write_bytes(b'{"name":"BBBB"}'), split=True):
            with self.assertRaisesRegex(ValueError, 'changed'):
                read_regular(self.path, 64)
        self.assertEqual(read_regular(self.path, 64), b'{"name":"BBBB"}')

    def test_truncation_after_read_is_rejected(self):
        with self.edit_during_read(lambda: self.path.write_bytes(b'{}')):
            with self.assertRaisesRegex(ValueError, 'changed'):
                read_regular(self.path, 64)
        self.assertEqual(read_regular(self.path, 64), b'{}')

    def test_growth_after_read_still_respects_limit(self):
        with self.edit_during_read(lambda: self.path.write_bytes(b'x' * 65)):
            with self.assertRaisesRegex(ValueError, 'size limit'):
                read_regular(self.path, 64)

    def test_stable_read_and_existing_symlink_policy(self):
        expected = self.path.read_bytes()
        self.assertEqual(read_regular(self.path, len(expected)), expected)
        with self.assertRaises(ValueError):
            read_regular(self.path, len(expected) - 1)
        link = self.path.with_name('link.json')
        link.symlink_to(self.path)
        with self.assertRaises(OSError):
            read_regular(link, 64)
        self.assertEqual(read_regular(link, 64, follow_symlinks=True), expected)
        fifo = self.path.with_name('fifo')
        os.mkfifo(fifo)
        with self.assertRaises(ValueError):
            read_regular(fifo, 64)

    def test_nonregular_or_oversized_never_opened_for_read(self):
        fifo = self.path.with_name('fifo')
        os.mkfifo(fifo)
        link = self.path.with_name('link')
        link.symlink_to(self.path)
        original = os.open
        for path, limit, error in ((fifo, 64, ValueError),
                                   (self.path.parent, 64, ValueError),
                                   (link, 64, OSError),
                                   (self.path, 1, ValueError)):
            with self.subTest(path=path), patch('apps.lab.file_io.os.open', wraps=original) as opened:
                with self.assertRaises(error):
                    read_regular(path, limit)
                self.assertEqual(len(opened.call_args_list), 1)
                self.assertTrue(opened.call_args.args[1] & os.O_PATH)

    def test_ancestor_replacement_during_read_is_rejected(self):
        folder = self.path.parent / 'selected'
        folder.mkdir()
        path = folder / 'state.json'
        path.write_bytes(b'original')
        displaced = folder.with_name('displaced')

        def replace():
            folder.rename(displaced)
            folder.mkdir()
            path.write_bytes(b'replacement')

        with self.edit_during_read(replace):
            with self.assertRaisesRegex(ValueError, 'changed'):
                read_regular(path, 64)
        self.assertEqual(path.read_bytes(), b'replacement')
        self.assertEqual((displaced / path.name).read_bytes(), b'original')

    def test_reopen_failure_does_not_report_missing_state_or_leak_pin(self):
        original = os.open
        descriptors = []

        def opened(path, flags):
            if descriptors:
                raise FileNotFoundError('procfd unavailable')
            fd = original(path, flags)
            descriptors.append(fd)
            return fd

        with patch('apps.lab.file_io.os.open', side_effect=opened):
            with self.assertRaises(ValueError):
                read_regular(self.path, 64)
        with self.assertRaises(OSError):
            os.fstat(descriptors[0])
        self.assertTrue(self.path.exists())

    def test_fdopen_failure_closes_both_descriptors(self):
        original = os.open
        descriptors = []

        def opened(path, flags):
            fd = original(path, flags)
            descriptors.append(fd)
            return fd

        with patch('apps.lab.file_io.os.open', side_effect=opened), \
             patch('apps.lab.file_io.os.fdopen', side_effect=RuntimeError('stream failed')):
            with self.assertRaises(RuntimeError):
                read_regular(self.path, 64)
        for fd in descriptors:
            try:
                os.fstat(fd)
            except OSError:
                continue
            os.close(fd)
            self.fail('descriptor leaked')
        self.assertEqual(len(descriptors), 2)

    def test_existing_read_budget_survives_inaccurate_initial_stat(self):
        self.path.write_bytes(b'x' * 65)
        info = os.stat(self.path)
        reported = os.stat_result((*info[:6], 0, *info[7:]))
        with patch('apps.lab.file_io.os.fstat', return_value=reported):
            with self.assertRaisesRegex(ValueError, 'size limit'):
                read_regular(self.path, 64)


if __name__ == '__main__':
    unittest.main()
