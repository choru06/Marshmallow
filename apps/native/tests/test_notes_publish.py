"""Regression tests for durable, non-replacing note export publication."""
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apps.native.notes_files import publish_new_file
from apps.native.notes_store import NotesError


class NotesPublishTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "한글 backup.json"

    def publish(self):
        with publish_new_file(self.path) as stream:
            stream.write(b"complete backup")
            self.assertFalse(self.path.exists())

    def test_content_and_directory_synced_in_order(self):
        events = []
        sync = os.fsync

        def observe(fd):
            is_directory = stat.S_ISDIR(os.fstat(fd).st_mode)
            events.append(is_directory)
            if is_directory:
                self.assertEqual(os.fstat(fd).st_ino, self.root.stat().st_ino)
                self.assertEqual(self.path.read_bytes(), b"complete backup")
                self.assertFalse(list(self.root.glob(".mallow-notes-*")))
            else:
                self.assertFalse(self.path.exists())
            sync(fd)

        with patch("apps.native.notes_files.os.fsync", side_effect=observe):
            self.publish()
        self.assertEqual(events, [False, True])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_directory_sync_error_retains_complete_file_and_reports_uncertainty(self):
        sync = os.fsync

        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError("directory sync failed")
            sync(fd)

        with patch("apps.native.notes_files.os.fsync", side_effect=fail_directory):
            with self.assertRaisesRegex(NotesError, "export-sync-failed"):
                self.publish()
        self.assertEqual(self.path.read_bytes(), b"complete backup")
        self.assertFalse(list(self.root.glob(".mallow-notes-*")))

    def test_file_sync_failure_and_existing_names_remain_non_destructive(self):
        with patch("apps.native.notes_files.os.fsync", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.publish()
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            with publish_new_file(self.path) as stream:
                stream.write(b"replace")
        self.assertEqual(self.path.read_bytes(), b"keep")
        self.path.unlink()
        target = self.root / "existing"
        target.write_bytes(b"original")
        self.path.symlink_to(target)
        with self.assertRaises(FileExistsError):
            with publish_new_file(self.path) as stream:
                stream.write(b"replace")
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), b"original")
        self.assertFalse(list(self.root.glob(".mallow-notes-*")))

    def test_parent_replacement_before_publication_aborts_export(self):
        parent = self.root / "destination"
        moved = self.root / "moved"
        parent.mkdir()
        path = parent / self.path.name
        with self.assertRaises(OSError):
            with publish_new_file(path) as stream:
                stream.write(b"complete backup")
                parent.rename(moved)
                parent.mkdir()
                path.write_bytes(b"keep")
        self.assertEqual(path.read_bytes(), b"keep")
        self.assertEqual(list(moved.iterdir()), [])

    def test_parent_replacement_after_publication_reports_uncertainty(self):
        parent = self.root / "destination"
        moved = self.root / "moved"
        parent.mkdir()
        path = parent / self.path.name
        sync = os.fsync

        def replace_after_sync(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                parent.rename(moved)
                parent.mkdir()
                path.write_bytes(b"keep")

        with patch("apps.native.notes_files.os.fsync", side_effect=replace_after_sync):
            with self.assertRaisesRegex(NotesError, "export-sync-failed"):
                with publish_new_file(path) as stream:
                    stream.write(b"complete backup")
        self.assertEqual(path.read_bytes(), b"keep")
        self.assertEqual((moved / path.name).read_bytes(), b"complete backup")
        self.assertEqual(list(moved.iterdir()), [moved / path.name])
