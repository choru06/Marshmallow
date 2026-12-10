"""Directory enumeration must not approve an observed mixed snapshot."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native import files
from apps.native.files_preview import file_identity


class ScanConsistencyTests(unittest.TestCase):
    # Fault inject after entry stat, before publication. Forward all scan
    # classification inputs so the real fast path still executes.
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'project'
        self.folder.mkdir()
        self.source = self.folder / 'scene.blend'
        self.source.write_bytes(b'old')

    def test_scan_retries_after_entry_replacement(self):
        candidate = files._scan_hints
        before = file_identity(self.source.stat())
        # The scan detects a parent directory change, even if the clock has not ticked.
        os.utime(self.folder, (1, 1))
        directory_mtime = self.folder.stat().st_mtime_ns
        changes = []

        def replace(path, *args, **kwargs):
            if not changes:
                replacement = self.root / 'replacement'
                replacement.write_bytes(b'new scene')
                replacement.replace(self.source)
                (self.folder / 'render2.txt').write_text('render')
                self.assertNotEqual(self.folder.stat().st_mtime_ns, directory_mtime)
                changes.append(True)
            return candidate(path, *args, **kwargs)

        with patch.object(files, '_scan_hints', autospec=True, side_effect=replace), \
                patch.object(files.os, 'scandir', wraps=os.scandir) as scans:
            snapshot = files.scan_directory(str(self.folder))
        self.assertEqual(scans.call_count, 2)
        self.assertEqual([r['name'] for r in snapshot['rows']], ['render2.txt', 'scene.blend'])
        fresh = snapshot['identities'][str(self.source)]
        self.assertNotEqual(fresh[:2], before[:2])
        self.assertEqual(fresh, file_identity(self.source.stat()))

    def test_continuous_changes_stop_after_two_bounded_scans(self):
        candidate = files._scan_hints
        sequence = []

        def change(path, *args, **kwargs):
            # Change directory metadata on each attempt without adding rows.
            if path == str(self.source):
                stamp = self.folder.stat().st_mtime_ns + 1_000_000_000
                os.utime(self.folder, ns=(stamp, stamp))
                sequence.append(stamp)
            return candidate(path, *args, **kwargs)

        with patch.object(files, '_scan_hints', autospec=True, side_effect=change), \
                patch.object(files.os, 'scandir', wraps=os.scandir) as scans:
            with self.assertRaisesRegex(ValueError, 'directory changed during scan'):
                files.scan_directory(str(self.folder), limit=1)
        self.assertEqual(scans.call_count, 2)
        self.assertEqual(len(sequence), 2)

    def test_replaced_directory_is_not_retried_as_a_new_target(self):
        candidate = files._scan_hints
        retired = self.root / 'retired'

        def replace(path, *args, **kwargs):
            if not retired.exists():
                self.folder.rename(retired)
                self.folder.mkdir()
                (self.folder / 'different.txt').touch()
            return candidate(path, *args, **kwargs)

        with patch.object(files, '_scan_hints', autospec=True, side_effect=replace), \
                patch.object(files.os, 'scandir', wraps=os.scandir) as scans:
            with self.assertRaises(ValueError):
                files.scan_directory(str(self.folder))
        self.assertEqual(scans.call_count, 1)
        self.assertEqual((retired / self.source.name).read_bytes(), b'old')

    def test_stable_limited_scan_is_not_repeated(self):
        (self.folder / 'extra.txt').touch()
        with patch.object(files.os, 'scandir', wraps=os.scandir) as scans:
            snapshot = files.scan_directory(str(self.folder), limit=1)
        self.assertEqual(scans.call_count, 1)
        self.assertTrue(snapshot['limited'])
        self.assertEqual(len(snapshot['rows']), 1)
        self.assertEqual(len(snapshot['identities']), 1)

    def test_change_during_sort_also_retries(self):
        original = files._name_key
        os.utime(self.folder, (1, 1))
        directory_mtime = self.folder.stat().st_mtime_ns
        changes = []

        def sort_key(name):
            if not changes:
                (self.folder / 'render10.txt').touch()
                self.assertNotEqual(self.folder.stat().st_mtime_ns, directory_mtime)
                changes.append(True)
            return original(name)

        with patch.object(files, '_name_key', side_effect=sort_key), \
                patch.object(files.os, 'scandir', wraps=os.scandir) as scans:
            snapshot = files.scan_directory(str(self.folder))
        self.assertEqual(scans.call_count, 2)
        self.assertEqual([row['name'] for row in snapshot['rows']], ['render10.txt', 'scene.blend'])
