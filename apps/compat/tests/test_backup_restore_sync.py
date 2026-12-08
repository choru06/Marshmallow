# SPDX-License-Identifier: MIT
"""Restore durability: synchronize private directories once, before publication."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from apps.compat import backup


class RestoreSyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'prefixes'
        self.objects = Path(tmp.name) / 'objects'
        self.root.mkdir()
        self.objects.mkdir()
        entries = [{'path': ['drive_c'], 'type': 'directory'},
                   {'path': ['drive_c', 'empty'], 'type': 'directory'},
                   {'path': ['drive_c', 'nested'], 'type': 'directory'}]
        for path in [('system.reg',), ('user.reg',)] + [('drive_c', 'nested', str(i)) for i in range(12)]:
            data = '/'.join(path).encode()
            item = {'path': list(path), 'type': 'file', 'size': len(data), 'executable': False,
                    'sha256': hashlib.sha256(data).hexdigest()}
            obj = self.objects / backup.object_name(len(entries))
            obj.write_bytes(data)
            obj.chmod(0o600)
            entries.append(item)
        entries.append({'path': ['drive_c', 'nested', 'link'], 'type': 'link', 'target': '../empty'})
        self.manifest = {'version': 1, 'entries': entries,
                         'total_bytes': sum(item.get('size', 0) for item in entries)}
        self.manager = backup.BackupManager.__new__(backup.BackupManager)
        self.manager.prefixes = SimpleNamespace(open_root=self.open_root, names=lambda _: [])
        self.manager.open_backup = self.open_backup
        patcher = patch.object(backup, 'ensure_general_user')
        patcher.start()
        self.addCleanup(patcher.stop)

    @contextmanager
    def open_root(self, *, create=False):
        fd = os.open(self.root, backup.DIR)
        try:
            yield fd
        finally:
            os.close(fd)

    @contextmanager
    def open_backup(self, name):
        fd = os.open(self.objects, backup.DIR)
        try:
            yield self.manifest, fd
        finally:
            os.close(fd)

    def test_every_directory_synced_once_after_children_and_before_publication(self):
        real_sync = os.fsync
        directories, files = [], []

        def record(fd):
            path = Path(os.readlink(f'/proc/self/fd/{fd}'))
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                if path.name == 'nested':
                    self.assertTrue((path / 'link').is_symlink())
                    self.assertEqual(len(list(path.iterdir())), 13)
                directories.append(path.name if not path.name.startswith('.backup-stage-') else 'stage')
            else:
                files.append(path.name)
            real_sync(fd)

        with patch.object(backup.os, 'fsync', side_effect=record):
            self.manager.restore('saved', 'clone', allow_links=True)
        self.assertEqual(len(files), 14)
        self.assertCountEqual(directories, ['nested', 'empty', 'drive_c', 'stage', 'prefixes'])
        self.assertLess(directories.index('nested'), directories.index('drive_c'))
        self.assertLess(directories.index('empty'), directories.index('drive_c'))
        self.assertLess(directories.index('drive_c'), directories.index('stage'))
        self.assertLess(directories.index('stage'), directories.index('prefixes'))
        clone = self.root / 'clone'
        self.assertEqual((clone / 'drive_c/nested/11').read_bytes(), b'drive_c/nested/11')
        self.assertEqual(os.readlink(clone / 'drive_c/nested/link'), '../empty')

    def test_directory_sync_failure_never_publishes_restore(self):
        real_sync = os.fsync

        def fail(fd):
            if Path(os.readlink(f'/proc/self/fd/{fd}')).name == 'empty':
                raise OSError('directory sync failed')
            real_sync(fd)

        with patch.object(backup.os, 'fsync', side_effect=fail):
            with self.assertRaisesRegex(OSError, 'directory sync failed'):
                self.manager.restore('saved', 'clone', allow_links=True)
        self.assertEqual(list(self.root.iterdir()), [])
