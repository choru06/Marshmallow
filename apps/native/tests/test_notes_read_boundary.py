"""Test the last observed pathname and descriptor ownership with real files."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.notes_files import read_regular_file
from apps.native.notes_store import NotesError


class ReadBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'selected.txt'
        self.path.write_bytes(b'original')
        os.utime(self.path, ns=(1000000000, 1000000000))

    def read(self, limit=16):
        return read_regular_file(self.path, limit, 'invalid-document', 'document-limit')

    def test_same_inode_changes_at_last_path_observation(self):
        original = os.lstat
        for action, error in (('content', 'import-file-changed'), ('growth', 'document-limit'),
                              ('truncate', 'import-file-changed'), ('mode', 'import-file-changed')):
            with self.subTest(action=action):
                self.path.write_bytes(b'original')
                self.path.chmod(0o600)
                os.utime(self.path, ns=(1000000000, 1000000000))
                before = original(self.path)
                def final_stat(path):
                    if action == 'content':
                        # Preserve mtime but cross the filesystem timestamp tick.
                        time.sleep(.02)
                        self.path.write_bytes(b'modified')
                        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
                    elif action == 'growth':
                        self.path.write_bytes(b'x' * 17)
                    elif action == 'truncate':
                        self.path.write_bytes(b'')
                    else:
                        self.path.chmod(0o644)
                    result = original(path)
                    self.assertEqual(result.st_ino, before.st_ino)
                    return result
                with patch('apps.native.notes_files.os.lstat', side_effect=final_stat):
                    with self.assertRaisesRegex(NotesError, error):
                        self.read()

    def test_fdopen_failure_closes_both_real_descriptors(self):
        original = os.open
        descriptors = []
        def opened(*args, **kwargs):
            fd = original(*args, **kwargs)
            descriptors.append(fd)
            return fd
        try:
            with patch('apps.native.notes_files.os.open', side_effect=opened), \
                 patch('apps.native.notes_files.os.fdopen', side_effect=RuntimeError('buffer failed')):
                with self.assertRaisesRegex(RuntimeError, 'buffer failed'):
                    self.read()
            self.assertEqual(len(descriptors), 2)
            for fd in descriptors:
                with self.assertRaises(OSError):
                    os.fstat(fd)
        finally:
            for fd in descriptors:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def test_regular_file_and_ancestor_alias_remain_supported(self):
        self.assertEqual(self.read(8), b'original')
        alias = self.root / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(read_regular_file(alias / self.path.name, 8, 'invalid', 'limit'), b'original')
