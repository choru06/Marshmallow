"""The backup reader owns both descriptors even if buffering fails."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import planning_backup as backup


class PlanningBackupDescriptorTests(unittest.TestCase):
    def test_wrapper_failure_closes_both_descriptors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'backup.jsonl'
            path.write_bytes(b'fixture')
            real = os.open
            for error in (OSError('wrapper failed'), RuntimeError('wrapper failed')):
                with self.subTest(error=type(error)):
                    opened = []
                    def observe(*args, **kwargs):
                        fd = real(*args, **kwargs)
                        opened.append(fd)
                        return fd
                    try:
                        with patch.object(os, 'open', side_effect=observe), patch.object(os, 'fdopen', side_effect=error):
                            with self.assertRaisesRegex(type(error), 'wrapper failed'):
                                backup.inspect_backup('tasks', path)
                        self.assertEqual(len(opened), 2)
                        for fd in opened:
                            with self.assertRaises(OSError):
                                os.fstat(fd)
                    finally:
                        for fd in opened:
                            try:
                                os.close(fd)
                            except OSError:
                                pass

    def test_normal_partial_and_exceptional_reads_close_descriptors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'backup.jsonl'
            path.write_bytes(b'fixture')
            before = len(os.listdir('/proc/self/fd'))
            with backup._open_backup(path) as stream:
                self.assertEqual(stream.read(), b'fixture')
            with self.assertRaisesRegex(ValueError, 'source-changed'):
                with backup._open_backup(path) as stream:
                    stream.read(1)
            with self.assertRaisesRegex(RuntimeError, 'callback failed'):
                with backup._open_backup(path):
                    raise RuntimeError('callback failed')
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)
