"""Preserve the identity of staged project entries across child publication."""
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native import files_folder_copy
from apps.native.files_copy import copy_file
from apps.native.files_mutations import directory_identity, entry_identity
from apps.native.files_preview import file_identity


class FolderStagingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'project'
        self.source.mkdir()
        (self.source / 'a.txt').write_text('original')
        (self.source / 'b.txt').write_text('second')
        self.dest = self.root / 'backup'
        self.dest.mkdir()
        self.target = self.dest / self.source.name
        self.expected = entry_identity(self.source.stat())
        self.dest_id = directory_identity(self.dest.stat())

    def copy(self):
        return files_folder_copy.copy_folder(str(self.source), self.expected,
                                            str(self.dest), self.dest_id, Event())

    def staged(self):
        return next(self.dest.glob('.mallow-folder-*')) / self.source.name

    def test_child_replaced_during_directory_sync_is_not_adopted(self):
        sync = os.fsync
        intervened = []

        def replace(fd):
            sync(fd)
            if intervened or not list(self.dest.glob('.mallow-folder-*')):
                return
            staged = self.staged()
            if directory_identity(os.fstat(fd)) == directory_identity(staged.stat()) and (staged / 'a.txt').exists():
                replacement = self.root / 'foreign'
                replacement.write_text('external')
                replacement.replace(staged / 'a.txt')
                intervened.append(True)

        with patch('os.fsync', side_effect=replace), self.assertRaises((OSError, ValueError)):
            self.copy()
        self.assertEqual(intervened, [True])
        self.assertFalse(self.target.exists())
        self.assertEqual((self.staged() / 'a.txt').read_text(), 'external')
        self.assertEqual((self.source / 'a.txt').read_text(), 'original')

    def test_replaced_parent_never_receives_next_child(self):
        sync = os.fsync
        retired = self.root / 'retired'
        attempts = []

        def replace(fd):
            sync(fd)
            if retired.exists() or not list(self.dest.glob('.mallow-folder-*')):
                return
            staged = self.staged()
            if directory_identity(os.fstat(fd)) == directory_identity(staged.stat()) and (staged / 'a.txt').exists():
                staged.rename(retired)
                staged.mkdir()
                (staged / 'foreign').write_text('keep')
                (staged / 'a.txt').write_text('foreign first')

        def observe(*args, **kwargs):
            if Path(args[0]).name == 'b.txt':
                attempts.append(args[3])
            return copy_file(*args, **kwargs)

        with patch('os.fsync', side_effect=replace), \
                patch('apps.native.files_folder_copy.copy_file', side_effect=observe), \
                self.assertRaises((OSError, ValueError)):
            self.copy()
        self.assertTrue(retired.is_dir())
        self.assertFalse(self.target.exists())
        self.assertEqual((self.staged() / 'foreign').read_text(), 'keep')
        self.assertEqual(attempts, [])
        self.assertFalse((self.staged() / 'b.txt').exists())

    def test_staging_checked_after_final_source_scan(self):
        plan = files_folder_copy._plan
        source_scans = 0

        def intervene(fd, expected, dest, cancel):
            nonlocal source_scans
            rows = plan(fd, expected, dest, cancel)
            if expected == self.expected:
                source_scans += 1
                if source_scans == 2:
                    (self.staged() / 'a.txt').write_text('external')
            return rows

        with patch('apps.native.files_folder_copy._plan', side_effect=intervene), \
                self.assertRaises((OSError, ValueError)):
            self.copy()
        self.assertEqual(source_scans, 2)
        self.assertFalse(self.target.exists())
        self.assertEqual((self.staged() / 'a.txt').read_text(), 'external')

    def test_unverified_stage_directory_is_not_removed(self):
        fstat = os.fstat

        def fail(fd):
            name = os.readlink(f'/proc/self/fd/{fd}')
            if Path(name).name.startswith('.mallow-folder-'):
                raise OSError('staging identity unavailable')
            return fstat(fd)

        with patch('os.fstat', side_effect=fail), self.assertRaises(OSError):
            self.copy()
        self.assertFalse(self.target.exists())
        stages = list(self.dest.glob('.mallow-folder-*'))
        self.assertEqual(len(stages), 1)
        self.assertEqual(list(stages[0].iterdir()), [])

    def test_child_receipt_matches_pinned_output_after_cleanup(self):
        path = self.source / 'a.txt'
        received = []
        self.assertTrue(copy_file(str(path), file_identity(path.stat()), str(self.dest),
                                  self.dest_id, Event(), record_published=received.append))
        self.assertEqual(received, [entry_identity((self.dest / path.name).stat())])
