# SPDX-License-Identifier: MIT
"""Check the destination identity after the final durable backup/restore step."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from apps.compat import vm_backup as m
from apps.compat.core import CompatError
from apps.compat.vm import VMRequest


class VMBackupDestinationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'original.iso'
        self.source.write_bytes(b'approved media')
        self.parent = self.root / 'selected'
        self.parent.mkdir()
        self.destination = self.parent / 'result'
        self.displaced = self.root / 'displaced'
        self.req = VMRequest('', str(self.source), 2048, 2, 'tcg', False)
        self.plan = SimpleNamespace(request=self.req)
        self.store = SimpleNamespace(plan=Mock(return_value=self.plan),
                                     planner=Mock(return_value=self.plan),
                                     add=Mock(return_value={'id': 'restored'}))
        for fixture in (patch.object(m, 'locked_media', self.locked_media),
                        patch.object(m, 'read_backup', return_value=self.req),
                        patch.object(m.os, 'geteuid', return_value=1000)):
            fixture.start()
            self.addCleanup(fixture.stop)

    @contextmanager
    def locked_media(self, plan):
        self.assertIs(plan, self.plan)
        with self.source.open('rb') as stream:
            evidence = (None,) * 5 + (self.source.stat().st_size,)
            yield {'iso': (stream.fileno(), evidence)}, None, lambda: None

    def run_operation(self, restore):
        if restore:
            return m.restore_vm(str(self.root / 'backup'), str(self.destination),
                                'Recovered', offline=True, store=self.store)
        return m.backup_vm('original', str(self.destination), offline=True, store=self.store)

    def replace_on_sync(self, restore, parent=False):
        sync = os.fsync
        fired = []

        def swap(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode) and self.destination.exists() and os.path.samestat(
                    self.destination.stat(), os.fstat(fd)):
                fired.append(True)
                if parent:
                    self.parent.rename(self.displaced)
                    self.parent.mkdir()
                else:
                    self.destination.rename(self.displaced)
                self.destination.mkdir(mode=0o700)
                (self.destination / 'boot.iso').write_bytes(b'foreign media')

        before = len(os.listdir('/proc/self/fd'))
        with patch.object(m.os, 'fsync', side_effect=swap):
            with self.assertRaises(CompatError):
                self.run_operation(restore)
        self.assertEqual(fired, [True])
        self.store.add.assert_not_called()
        self.assertEqual((self.destination / 'boot.iso').read_bytes(), b'foreign media')
        old = self.displaced / 'result' if parent else self.displaced
        self.assertEqual((old / 'boot.iso').read_bytes(), b'approved media')
        self.assertEqual((old / 'manifest.json').exists(), not restore)
        self.assertEqual(self.source.read_bytes(), b'approved media')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_backup_does_not_report_replaced_directory_as_success(self):
        self.replace_on_sync(False)

    def test_restore_does_not_register_replaced_directory(self):
        self.replace_on_sync(True)

    def test_restore_does_not_register_replaced_parent(self):
        self.replace_on_sync(True, parent=True)

    def test_normal_backup_and_restore(self):
        result = self.run_operation(False)
        self.assertEqual(result['status'], 'backup-created')
        self.assertEqual(json.loads((self.destination / 'manifest.json').read_bytes())['request']['iso'], 'boot.iso')
        self.assertEqual((self.destination / 'boot.iso').read_bytes(), b'approved media')
        self.destination = self.parent / 'restored'
        result = self.run_operation(True)
        self.assertEqual(result['status'], 'profile-restored')
        self.store.add.assert_called_once()
        self.assertEqual(self.store.add.call_args.args[1].iso, str(self.destination / 'boot.iso'))
        self.assertEqual((self.destination / 'boot.iso').read_bytes(), b'approved media')


    def change_media_on_sync(self, restore, stage, *, edit=False):
        sync = os.fsync
        media = self.destination / 'boot.iso'
        fired = []

        def swap(fd):
            sync(fd)
            selected = {'copy': media, 'manifest': self.destination / '.manifest.tmp',
                        'final': self.destination}[stage]
            if not fired and selected.exists() and os.path.samestat(selected.stat(), os.fstat(fd)):
                fired.append(True)
                if edit:
                    old = media.stat()
                    media.write_bytes(b'foreign! media')
                    os.utime(media, ns=(old.st_atime_ns, old.st_mtime_ns))
                else:
                    media.rename(self.displaced)
                    media.write_bytes(b'foreign! media')
                    media.chmod(0o600)

        before = len(os.listdir('/proc/self/fd'))
        with patch.object(m.os, 'fsync', side_effect=swap):
            with self.assertRaises(CompatError):
                self.run_operation(restore)
        self.assertEqual(fired, [True])
        self.store.add.assert_not_called()
        self.assertEqual(media.read_bytes(), b'foreign! media')
        if not edit:
            self.assertEqual(self.displaced.read_bytes(), b'approved media')
        self.assertEqual((self.destination / 'manifest.json').exists(), stage == 'final' and not restore)
        self.assertEqual(self.source.read_bytes(), b'approved media')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_backup_rejects_replaced_output_during_copy_sync(self):
        self.change_media_on_sync(False, 'copy')

    def test_restore_rejects_replaced_output_during_copy_sync(self):
        self.change_media_on_sync(True, 'copy')

    def test_backup_rejects_same_inode_edit_before_manifest_publication(self):
        self.change_media_on_sync(False, 'manifest', edit=True)

    def test_same_tick_edit_is_rejected_before_publication_and_registration(self):
        stamp = m.file_stamp

        def coarse_stamp(info):
            # The edit restores mtime. Model a filesystem where ctime has
            # not advanced either, without changing the actual file writes.
            return (*stamp(info)[:-1], 0)

        with patch.object(m, 'file_stamp', side_effect=coarse_stamp):
            self.change_media_on_sync(False, 'manifest', edit=True)
            self.destination = self.parent / 'restored'
            self.change_media_on_sync(True, 'final', edit=True)

    def test_backup_rejects_replaced_output_during_final_sync(self):
        self.change_media_on_sync(False, 'final')

    def test_restore_rejects_replaced_output_during_final_sync(self):
        self.change_media_on_sync(True, 'final')

    def test_backup_rejects_replaced_tpm_directory_before_manifest(self):
        from dataclasses import replace
        tpm_source = self.root / 'source-tpm'
        tpm_source.mkdir(mode=0o700)
        state = tpm_source / 'tpm2-00.permall'
        state.write_bytes(b'guest state')
        self.req = replace(self.req, tpm_state=str(tpm_source))
        self.plan.request = self.req
        info = state.stat()
        entry = (state.name, info.st_dev, info.st_ino, info.st_uid, info.st_mode,
                 info.st_size, info.st_mtime_ns, info.st_ctime_ns)

        @contextmanager
        def media(plan):
            with self.source.open('rb') as stream:
                fd = os.open(tpm_source, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    evidence = (None,) * 5 + (self.source.stat().st_size,)
                    yield {'iso': (stream.fileno(), evidence)}, (fd, ((entry,),)), lambda: None
                finally:
                    os.close(fd)

        sync = os.fsync
        fired = []
        def swap(fd):
            sync(fd)
            marker = self.destination / '.manifest.tmp'
            if not fired and marker.exists() and os.path.samestat(marker.stat(), os.fstat(fd)):
                fired.append(True)
                target = self.destination / 'tpm'
                target.rename(self.displaced)
                target.mkdir(mode=0o700)
                (target / state.name).write_bytes(b'foreign state')

        with patch.object(m, 'locked_media', media), patch.object(m.os, 'fsync', side_effect=swap):
            with self.assertRaises(CompatError):
                self.run_operation(False)
        self.assertEqual(fired, [True])
        self.assertFalse((self.destination / 'manifest.json').exists())
        self.assertEqual((self.displaced / state.name).read_bytes(), b'guest state')
        self.assertEqual((self.destination / 'tpm' / state.name).read_bytes(), b'foreign state')
        self.assertEqual(state.read_bytes(), b'guest state')

    def test_backup_rejects_replaced_converted_disk_before_manifest(self):
        from dataclasses import replace
        disk = self.root / 'source.raw'
        disk.write_bytes(b'guest data')
        self.req = replace(self.req, disk=str(disk), iso='', writable=True)
        self.plan.request = self.req

        @contextmanager
        def media(plan):
            with disk.open('rb') as stream:
                evidence = (None,) * 5 + (disk.stat().st_size,)
                yield {'disk': (stream.fileno(), evidence)}, None, lambda: None

        def convert(source, destination, fd, evidence, *, on_published=None):
            target = Path(destination)
            target.write_bytes(os.pread(fd, evidence[5], 0))
            target.chmod(0o600)
            if on_published is not None:
                on_published(m.file_stamp(target.stat()))

        sync = os.fsync
        fired = []
        def swap(fd):
            sync(fd)
            marker = self.destination / '.manifest.tmp'
            if not fired and marker.exists() and os.path.samestat(marker.stat(), os.fstat(fd)):
                fired.append(True)
                target = self.destination / 'disk.raw'
                target.rename(self.displaced)
                target.write_bytes(b'foreign data')
                target.chmod(0o600)

        with patch.object(m, 'locked_media', media), patch.object(m, 'copy_pinned_disk', convert), \
                patch.object(m.os, 'fsync', side_effect=swap):
            with self.assertRaises(CompatError):
                self.run_operation(False)
        self.assertEqual(fired, [True])
        self.assertFalse((self.destination / 'manifest.json').exists())
        self.assertEqual(self.displaced.read_bytes(), b'guest data')
        self.assertEqual((self.destination / 'disk.raw').read_bytes(), b'foreign data')
        self.assertEqual(disk.read_bytes(), b'guest data')


if __name__ == '__main__':
    unittest.main()
