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

    def change_manifest_preserving_mtime(self):
        info = self.manifest.stat()
        raw = self.manifest.read_bytes()
        changed = raw.replace(b'disk.raw', b'evil.raw')
        self.assertNotEqual(changed, raw)
        self.assertEqual(len(changed), len(raw))
        self.manifest.write_bytes(changed)
        os.utime(self.manifest, ns=(info.st_atime_ns, info.st_mtime_ns))
        return changed

    def test_same_size_edit_during_link_is_not_success(self):
        link = os.link
        changed = []

        def publish(*args, **kwargs):
            link(*args, **kwargs)
            changed.append(self.change_manifest_preserving_mtime())

        with patch.object(vm_backup.os, 'link', side_effect=publish):
            with self.assertRaises(CompatError):
                self.write()
        self.assertEqual(self.manifest.read_bytes(), changed[0])
        self.assertEqual(self.stage.read_bytes(), changed[0])

    def test_same_size_edit_during_unlink_is_not_success(self):
        unlink = os.unlink
        changed = []

        def cleanup(*args, **kwargs):
            unlink(*args, **kwargs)
            changed.append(self.change_manifest_preserving_mtime())

        with patch.object(vm_backup.os, 'unlink', side_effect=cleanup):
            with self.assertRaises(CompatError):
                self.write()
        self.assertEqual(self.manifest.read_bytes(), changed[0])
        self.assertFalse(self.stage.exists())

    def test_restrictive_umask_still_publishes_private_readable_manifest(self):
        previous = os.umask(0o777)
        try:
            self.write()
        finally:
            os.umask(previous)
        self.assertEqual(stat.S_IMODE(self.manifest.stat().st_mode), 0o600)
        self.assertEqual(json.loads(self.manifest.read_bytes())['request']['disk'], 'disk.raw')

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
