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


if __name__ == '__main__':
    unittest.main()
