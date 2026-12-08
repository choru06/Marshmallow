import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from apps.native.disk_scan import scan


class DiskConsistencyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'root'
        self.root.mkdir()

    def populate(self, folder, count=256):
        for i in range(count):
            (folder / str(i)).write_bytes(b'x')

    def test_replaced_root_does_not_publish_old_path(self):
        self.populate(self.root)
        moved = self.root.with_name('moved')

        def replace(count):
            self.root.rename(moved)
            self.root.mkdir()
            (self.root / 'keep').write_bytes(b'new directory')

        with self.assertRaisesRegex(ValueError, 'root-directory-changed'):
            scan(self.root, progress=replace)
        self.assertEqual((self.root / 'keep').read_bytes(), b'new directory')
        self.assertEqual(len(list(moved.iterdir())), 256)

    def test_nested_directory_mutation_is_partial(self):
        child = self.root / 'sub'
        child.mkdir()
        self.populate(child)
        # A create within the same filesystem clock tick may keep both stamps.
        os.utime(child, ns=(1_000_000_000, 1_000_000_000))

        def change(count):
            (child / 'new').write_bytes(b'new')

        result = scan(self.root, progress=change)
        self.assertFalse(result['complete'])
        self.assertGreaterEqual(result['counters']['changed'], 1)
        self.assertEqual(result['reason'], '')
        self.assertEqual(result['path'], str(self.root))
        self.assertGreater(result['logical'], 0)

    def test_default_deadline_includes_suspend(self):
        with patch('apps.native.disk_scan.time.clock_gettime', side_effect=[0, 20]) as clock:
            result = scan(self.root)
        self.assertEqual(result['reason'], 'time-limit')
        self.assertFalse(result['complete'])
        self.assertTrue(all(call.args == (time.CLOCK_BOOTTIME,) for call in clock.call_args_list))

    def test_cancel_during_final_entry_is_not_success(self):
        self.populate(self.root)
        cancelled = [False]

        def progress(count):
            cancelled[0] = True

        result = scan(self.root, lambda: cancelled[0], progress=progress)
        self.assertEqual(result['reason'], 'cancelled')
        self.assertFalse(result['complete'])
        self.assertEqual(result['counters']['entries'], 256)

    def test_unchanged_folder_is_complete_and_descriptors_are_closed(self):
        self.populate(self.root, 3)
        before = len(os.listdir('/proc/self/fd'))
        result = scan(self.root)
        self.assertEqual(result['logical'], 3)
        self.assertTrue(result['complete'])
        self.assertEqual(result['counters']['changed'], 0)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
