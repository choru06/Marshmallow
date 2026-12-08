"""Metadata changes invalidate visible file information and lost watches rebind."""
import os
import select
import struct
import tempfile
import unittest
from pathlib import Path

from apps.native.files_write_watch import DirectoryWriteWatch, classify_events


class MetadataWatchTests(unittest.TestCase):
    def test_chmod_and_utime_trigger_refresh_without_write(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'scene.blend'
            path.write_bytes(b'fixture')
            with DirectoryWriteWatch(root) as watch:
                for mutate in (lambda: path.chmod(0o700), lambda: os.utime(path, ns=(123456789, 123456789))):
                    with self.subTest(mutate=mutate):
                        mutate()
                        self.assertTrue(select.select([watch.fd], [], [], .25)[0])
                        self.assertEqual(watch.drain(), (True, False))
                        self.assertEqual(watch.drain(), (False, False))

    def test_direct_directory_metadata_refreshes_but_not_nested_file(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'nested'
            folder.mkdir()
            child = folder / 'scene.blend'
            child.write_bytes(b'fixture')
            with DirectoryWriteWatch(root) as watch:
                child.chmod(0o700)
                self.assertFalse(select.select([watch.fd], [], [], .05)[0])
                folder.chmod(0o700)
                self.assertTrue(select.select([watch.fd], [], [], .25)[0])
                self.assertEqual(watch.drain(), (True, False))

    def test_read_only_does_not_trigger_metadata_refresh(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'scene.blend'
            path.write_bytes(b'fixture')
            with DirectoryWriteWatch(root) as watch:
                path.read_bytes()
                path.stat()
                self.assertFalse(select.select([watch.fd], [], [], .05)[0])

    def test_overflow_retires_watch_because_ignored_event_may_be_lost(self):
        overflow = struct.pack('=iIII', -1, 0x4000, 0, 0)
        self.assertEqual(classify_events(overflow, 7), (True, True))
        self.assertEqual(classify_events(overflow + struct.pack('=iIII', 7, 8, 0, 0), 7), (True, True))

    def test_attribute_events_for_other_watches_are_ignored(self):
        self.assertEqual(classify_events(struct.pack('=iIII', 6, 4, 0, 0), 7), (False, False))
