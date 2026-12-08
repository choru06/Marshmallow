"""Folder staging batches directory barriers without weakening publication."""
import errno
import os
import stat
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_copy import copy_file
from apps.native.files_folder_copy import copy_folder
from apps.native.files_mutations import directory_identity, entry_identity
from apps.native.files_preview import file_identity


class FolderSyncTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source = root / 'project'
        self.source.mkdir()
        (self.source / 'nested').mkdir()
        (self.source / 'empty').mkdir()
        for name in ('a.txt', 'b.txt', 'nested/c.txt', 'nested/d.txt'):
            (self.source / name).write_text(name, encoding='utf-8')
        self.dest = root / 'backup'
        self.dest.mkdir()
        self.target = self.dest / self.source.name
        self.dest_id = directory_identity(self.dest.stat())
        self.cancel = Event()

    def copy(self):
        return copy_folder(str(self.source), entry_identity(self.source.stat()),
                           str(self.dest), self.dest_id, self.cancel)

    def test_sync_each_staged_directory_once_after_all_data(self):
        real_sync = os.fsync
        barriers = []

        def sync(fd):
            info = os.fstat(fd)
            if stat.S_ISREG(info.st_mode):
                self.assertFalse(self.target.exists())
                barriers.append('data')
            else:
                path = Path(os.readlink(f'/proc/self/fd/{fd}'))
                if path == self.dest:
                    self.assertTrue(self.target.is_dir())
                    self.assertEqual(list(self.dest.iterdir()), [self.target])
                    barriers.append('destination')
                elif path.name.startswith('.mallow-folder-'):
                    self.assertTrue(self.target.is_dir())
                    barriers.append('stage')
                else:
                    self.assertFalse(self.target.exists())
                    barriers.append(path.name)
            real_sync(fd)

        with patch('os.fsync', side_effect=sync):
            self.assertTrue(self.copy())
        self.assertEqual(barriers, ['data'] * 4 + ['nested', 'empty', 'project',
                                                  'stage', 'destination'])
        for source in self.source.rglob('*.txt'):
            self.assertEqual((self.target / source.relative_to(self.source)).read_bytes(),
                             source.read_bytes())
        self.assertTrue((self.target / 'empty').is_dir())

    def test_staged_directory_sync_failure_never_publishes(self):
        real_sync = os.fsync
        calls = []

        def sync(fd):
            info = os.fstat(fd)
            if stat.S_ISREG(info.st_mode):
                calls.append('data')
            elif Path(os.readlink(f'/proc/self/fd/{fd}')).name == 'nested':
                calls.append('directory')
                raise OSError(errno.EIO, 'directory sync')
            real_sync(fd)

        with patch('os.fsync', side_effect=sync), self.assertRaises(OSError):
            self.copy()
        self.assertEqual(calls, ['data'] * 4 + ['directory'])
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(len(list(self.source.rglob('*.txt'))), 4)

    def test_standalone_copy_still_requires_directory_sync(self):
        source = self.source / 'a.txt'
        real_sync = os.fsync
        barriers = []

        def sync(fd):
            barriers.append('directory' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'data')
            real_sync(fd)

        with patch('os.fsync', side_effect=sync):
            self.assertTrue(copy_file(str(source), file_identity(source.stat()),
                                      str(self.dest), self.dest_id, self.cancel))
        self.assertEqual(barriers, ['data', 'directory'])
        self.assertEqual((self.dest / source.name).read_bytes(), source.read_bytes())
