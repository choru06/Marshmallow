"""Linux kernel regression coverage for in-place file saves."""
import os
import select
import struct
import tempfile
import unittest
from pathlib import Path

from apps.native.files_write_watch import DirectoryWriteWatch, classify_events


class DirectoryWriteWatchTests(unittest.TestCase):
    def test_existing_file_save_detected_without_directory_entry_change(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'scene.blend'
            path.write_bytes(b'old')
            before = path.stat().st_ino
            with DirectoryWriteWatch(root) as watch:
                with path.open('ab') as stream:
                    stream.write(b'new content')
                self.assertEqual(path.stat().st_ino, before)
                self.assertTrue(select.select([watch.fd], [], [], 1)[0])
                self.assertEqual(watch.drain(), (True, False))
                self.assertEqual(watch.drain(), (False, False))

    def test_read_only_and_nested_writes_do_not_schedule_refresh(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'nested'
            folder.mkdir()
            child = folder / 'scene.blend'
            child.write_bytes(b'old')
            direct = Path(root) / 'direct.blend'
            direct.write_bytes(b'old')
            with DirectoryWriteWatch(root) as watch:
                direct.read_bytes()
                child.read_bytes()
                child.write_bytes(b'new')
                self.assertFalse(select.select([watch.fd], [], [], 0.05)[0])
                self.assertEqual(watch.drain(), (False, False))

    def test_batch_coalesces_and_close_is_idempotent(self):
        with tempfile.TemporaryDirectory() as root:
            watch = DirectoryWriteWatch(root)
            self.addCleanup(watch.close)
            for i in range(20):
                (Path(root) / str(i)).write_bytes(b'x')
            self.assertTrue(select.select([watch.fd], [], [], 1)[0])
            self.assertEqual(watch.drain(), (True, False))
            fd = watch.fd
            watch.close()
            watch.close()
            self.assertEqual(watch.fd, -1)
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_rename_retires_watch(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'before'
            path.mkdir()
            with DirectoryWriteWatch(str(path)) as watch:
                path.rename(Path(root) / 'after')
                self.assertTrue(select.select([watch.fd], [], [], 1)[0])
                self.assertEqual(watch.drain(), (True, True))

    def test_queue_overflow_requests_reconciliation(self):
        event = struct.pack('=iIII', -1, 0x4000, 0, 0)
        self.assertEqual(classify_events(event, 1), (True, False))
        with self.assertRaises(ValueError):
            classify_events(event[:-1], 1)

    def test_missing_folder_does_not_leak_fd(self):
        with tempfile.TemporaryDirectory() as root:
            before = len(os.listdir('/proc/self/fd'))
            with self.assertRaises(OSError):
                DirectoryWriteWatch(str(Path(root) / 'missing'))
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)
