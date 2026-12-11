"""Reject changed thumbnail targets at the worker-to-display boundary."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from apps.native.files_preview import file_identity, verify_path_identity
from apps.native.files_thumbnail_window import ThumbnailWindow, MAX_SOURCE

SOURCE = 'data:image/png;base64,AAAA'


class ThumbnailDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.folder = self.root / 'project'
        self.folder.mkdir()
        self.path = self.folder / 'scene.blend'
        self.path.write_bytes(b'old')
        self.key = str(self.path), file_identity(self.path.lstat())
        self.window = ThumbnailWindow()
        self.window.set_visible([self.key])
        self.job = self.window.next_job()

    def finish(self, source=SOURCE):
        return self.window.finish(self.job, source, verify=verify_path_identity)

    def test_same_size_and_mtime_replacement_rejected_and_new_identity_recovers(self):
        stamp = self.path.stat()
        replacement = self.folder / 'replacement'
        replacement.write_bytes(b'new')
        os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        replacement.replace(self.path)
        self.assertTrue(self.finish())
        self.assertEqual(self.window.source(str(self.path)), '')
        self.assertIsNone(self.window.next_job())
        fresh = str(self.path), file_identity(self.path.lstat())
        self.window.set_visible([fresh])
        self.job = self.window.next_job()
        self.assertTrue(self.finish(SOURCE + 'B'))
        self.assertEqual(self.window.source(str(self.path)), SOURCE + 'B')

    def test_ancestor_replacement_rejected_without_mutating_old_file(self):
        self.folder.rename(self.root / 'retired')
        self.folder.mkdir()
        self.path.write_bytes(b'new')
        self.assertTrue(self.finish())
        self.assertEqual(self.window.source(str(self.path)), '')
        self.assertEqual((self.root / 'retired' / self.path.name).read_bytes(), b'old')

    def test_removed_or_symlink_replacement_is_rejected(self):
        self.path.unlink()
        self.assertTrue(self.finish())
        self.assertEqual(self.window.source(str(self.path)), '')
        target = self.folder / 'other.blend'
        target.write_bytes(b'new')
        self.window.reset()
        self.window.set_visible([self.key])
        self.job = self.window.next_job()
        self.path.symlink_to(target)
        self.assertTrue(self.finish())
        self.assertEqual(self.window.source(str(self.path)), '')

    def test_current_source_only_requires_one_metadata_lookup(self):
        with patch('os.lstat', wraps=os.lstat) as lookup, \
                patch('os.open', side_effect=AssertionError('unexpected file open')), \
                patch('os.read', side_effect=AssertionError('unexpected file read')):
            self.assertTrue(self.finish())
        lookup.assert_called_once_with(str(self.path))
        self.assertEqual(self.window.source(str(self.path)), SOURCE)

    def test_retired_result_does_not_touch_filesystem(self):
        self.window.set_visible([])
        self.window.set_visible([self.key])
        with patch('os.lstat', side_effect=AssertionError('retired lookup')):
            self.assertFalse(self.finish())
        self.assertIsNotNone(self.window.next_job())
        self.assertEqual(self.window.source(str(self.path)), '')

    def test_failed_or_invalid_payload_never_needs_metadata_lookup(self):
        for source in ('', None, 'file:///private', SOURCE + 'A' * MAX_SOURCE):
            with self.subTest(source=type(source)), patch('os.lstat', side_effect=AssertionError('failed lookup')):
                self.window = ThumbnailWindow()
                self.window.set_visible([self.key])
                self.job = self.window.next_job()
                self.assertTrue(self.finish(source))
                self.assertIsNone(self.window.next_job())
                self.assertEqual(self.window.source(str(self.path)), '')

    def test_no_pending_completion_is_ignored(self):
        self.assertTrue(self.finish())
        self.assertFalse(self.window.finish(None, SOURCE, verify=verify_path_identity))
