# SPDX-License-Identifier: MIT
"""RAW disk creation uses the same verified publication boundary as QCOW2."""
import errno
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import qcow, vm
from apps.compat.core import CompatError


class RawDiskPublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.parent = self.root / 'selected'
        self.parent.mkdir()
        self.target = self.parent / 'guest.raw'
        user = patch.object(vm.os, 'geteuid', return_value=1000)
        user.start()
        self.addCleanup(user.stop)

    def create(self):
        return vm.create_disk(str(self.target), 1)

    def test_sparse_private_disk_is_published_only_after_file_sync(self):
        sync = os.fsync
        observed = []

        def check(fd):
            if stat.S_ISREG(os.fstat(fd).st_mode):
                observed.append(self.target.exists())
            sync(fd)

        with patch.object(qcow.os, 'fsync', side_effect=check), patch.object(qcow.subprocess, 'run') as run:
            result = self.create()
        run.assert_not_called()
        self.assertEqual(observed, [False])
        self.assertEqual(result['size_bytes'], 1024**3)
        self.assertEqual(self.target.stat().st_size, 1024**3)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o600)
        self.assertEqual(self.target.stat().st_nlink, 1)
        with self.target.open('rb') as stream:
            self.assertEqual(stream.read(4096), bytes(4096))
        self.assertEqual(list(self.parent.iterdir()), [self.target])

    def test_truncate_failure_leaves_no_final_name_or_stage(self):
        with patch.object(qcow.os, 'ftruncate', side_effect=OSError(errno.ENOSPC, 'fixture')):
            with self.assertRaises(CompatError):
                self.create()
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.parent.iterdir()), [])

    def test_replaced_parent_before_publication_is_rejected(self):
        sync = os.fsync
        displaced = self.root / 'displaced'

        def replace_parent(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.parent.rename(displaced)
                self.parent.mkdir()
                self.target.write_bytes(b'foreign')

        with patch.object(qcow.os, 'fsync', side_effect=replace_parent):
            with self.assertRaises(CompatError):
                self.create()
        with self.target.open('rb') as stream:
            self.assertEqual(stream.read(16), b'foreign')
        self.assertEqual(list(displaced.iterdir()), [])

    def test_concurrent_destination_is_never_overwritten(self):
        sync = os.fsync

        def create_competitor(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                with self.target.open('xb') as stream:
                    stream.write(b'foreign')

        with patch.object(qcow.os, 'fsync', side_effect=create_competitor):
            with self.assertRaises(CompatError):
                self.create()
        with self.target.open('rb') as stream:
            self.assertEqual(stream.read(16), b'foreign')
        self.assertEqual(list(self.parent.iterdir()), [self.target])

    def test_link_time_extra_alias_is_not_reported_as_success(self):
        link = os.link
        alias = self.root / 'alias.raw'

        def extra_link(*args, **kwargs):
            link(*args, **kwargs)
            link(self.target, alias)

        with patch.object(qcow.os, 'link', side_effect=extra_link):
            with self.assertRaises(CompatError):
                self.create()
        self.assertTrue(self.target.is_file())
        self.assertTrue(os.path.samefile(alias, self.target))

    def test_replacement_during_directory_sync_is_not_reported_as_success(self):
        sync = os.fsync
        displaced = self.root / 'original.raw'

        def replace_target(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode) and self.target.exists():
                self.target.rename(displaced)
                self.target.write_bytes(b'foreign')

        with patch.object(qcow.os, 'fsync', side_effect=replace_target):
            with self.assertRaises(CompatError):
                self.create()
        with self.target.open('rb') as stream:
            self.assertEqual(stream.read(16), b'foreign')
        self.assertEqual(displaced.stat().st_size, 1024**3)

    def test_existing_disk_is_preserved(self):
        self.target.write_bytes(b'keep')
        with self.assertRaises(CompatError):
            self.create()
        self.assertEqual(self.target.read_bytes(), b'keep')


if __name__ == '__main__':
    unittest.main()
