# SPDX-License-Identifier: MIT
"""Verify that VM backup completion markers belong to the written inode."""
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import vm_backup
from apps.compat.core import CompatError
from apps.compat.vm import VMRequest


class ManifestPublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fd = os.open(self.root, vm_backup.DIR_FLAGS)
        self.addCleanup(os.close, self.fd)
        self.req = VMRequest('disk.raw', '', 2048, 2, 'tcg', True)
        self.manifest = self.root / 'manifest.json'
        self.stage = self.root / '.manifest.tmp'
        self.foreign = b'foreign data'

    def write(self):
        vm_backup.write_manifest(self.fd, self.req)

    def test_staging_name_replaced_after_sync_is_not_published_or_deleted(self):
        sync = os.fsync

        def swap(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.stage.rename(self.root / 'approved')
                self.stage.write_bytes(self.foreign)

        with patch.object(vm_backup.os, 'fsync', side_effect=swap):
            with self.assertRaises(CompatError):
                self.write()
        self.assertFalse(self.manifest.exists())
        self.assertEqual(self.stage.read_bytes(), self.foreign)
        self.assertEqual(json.loads((self.root / 'approved').read_bytes())['request']['disk'], 'disk.raw')

    def test_staging_content_changed_after_sync_is_not_published(self):
        sync = os.fsync

        def mutate(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.stage.write_bytes(self.foreign)

        with patch.object(vm_backup.os, 'fsync', side_effect=mutate):
            with self.assertRaises(CompatError):
                self.write()
        self.assertFalse(self.manifest.exists())
        self.assertEqual(self.stage.read_bytes(), self.foreign)

    def test_published_name_replaced_after_directory_sync_is_not_success(self):
        sync = os.fsync

        def swap(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                self.manifest.rename(self.root / 'approved')
                self.manifest.write_bytes(self.foreign)

        with patch.object(vm_backup.os, 'fsync', side_effect=swap):
            with self.assertRaises(CompatError):
                self.write()
        self.assertEqual(self.manifest.read_bytes(), self.foreign)
        self.assertEqual(json.loads((self.root / 'approved').read_bytes())['request']['disk'], 'disk.raw')

    def test_normal_publication_and_collision(self):
        self.write()
        raw = self.manifest.read_bytes()
        self.assertEqual(json.loads(raw)['request']['disk'], 'disk.raw')
        self.assertEqual(self.manifest.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.manifest.stat().st_nlink, 1)
        self.assertFalse(self.stage.exists())
        with self.assertRaises(FileExistsError):
            self.write()
        self.assertEqual(self.manifest.read_bytes(), raw)


if __name__ == '__main__':
    unittest.main()
