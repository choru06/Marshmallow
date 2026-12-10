# SPDX-License-Identifier: MIT
"""Registration removal must not delete a replacement observed during history cleanup."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.catalog import Catalog
from apps.compat.core import CompatError, make_plan


class CatalogRemoveIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = self.root / 'engine'
        self.engine.write_bytes(b'fixture')
        self.engine.chmod(0o700)
        self.target = self.root / 'app.py'
        self.target.write_bytes(b'print(1)')
        self.store = Catalog(self.root / 'catalog', planner=lambda engine, target, prefix:
                             make_plan(engine, target, prefix, lookup=lambda _: str(self.engine)))
        self.id = self.store.add('App', 'python', str(self.target))['id']
        self.path = self.store.root / (self.id + '.json')
        self.raw = self.path.read_bytes()
        self.history = self.store.root / '.experience'
        self.history.mkdir(mode=0o700)
        self.log = self.history / self.path.name
        self.log.write_bytes(b'{"version":1,"runs":[]}')
        self.log.chmod(0o600)
        self.retired = self.root / 'retired'

    def inject(self, directory, mutation):
        sync = os.fsync
        expected = directory.stat()
        fired = []

        def swap(fd):
            sync(fd)
            if not fired and os.path.samestat(os.fstat(fd), expected):
                fired.append(True)
                mutation()

        before = len(os.listdir('/proc/self/fd'))
        with patch.object(os, 'fsync', side_effect=swap):
            with self.assertRaises(CompatError):
                self.store.remove(self.id)
        self.assertEqual(fired, [True])
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertEqual(self.target.read_bytes(), b'print(1)')

    def replace_record(self):
        self.path.rename(self.retired)
        self.path.write_bytes(self.raw)
        self.path.chmod(0o600)

    def replace_root(self):
        self.store.root.rename(self.retired)
        self.store.root.mkdir(mode=0o700)
        self.path.write_bytes(self.raw)
        self.path.chmod(0o600)

    def test_record_replacement_during_history_cleanup_is_preserved(self):
        self.inject(self.history, self.replace_record)
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertEqual(self.retired.read_bytes(), self.raw)

    def test_root_replacement_during_history_cleanup_preserves_old_record(self):
        self.inject(self.history, self.replace_root)
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertEqual((self.retired / self.path.name).read_bytes(), self.raw)

    def test_reappearing_record_after_removal_is_not_success(self):
        def recreate():
            self.path.write_bytes(self.raw)
            self.path.chmod(0o600)
        self.inject(self.store.root, recreate)
        self.assertEqual(self.path.read_bytes(), self.raw)

    def test_replaced_root_after_removal_is_not_success(self):
        self.inject(self.store.root, self.replace_root)
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertFalse((self.retired / self.path.name).exists())

    def test_normal_remove_keeps_other_records_and_media(self):
        other = self.store.add('Other', 'python', str(self.target))['id']
        other_path = self.store.root / (other + '.json')
        other_log = self.history / other_path.name
        other_log.write_bytes(b'keep')
        before = len(os.listdir('/proc/self/fd'))
        self.assertEqual(self.store.remove(self.id), {'id': self.id, 'removed': True, 'app_data_removed': False})
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertFalse(self.path.exists())
        self.assertFalse(self.log.exists())
        self.assertTrue(other_path.exists())
        self.assertEqual(other_log.read_bytes(), b'keep')
        self.assertEqual(self.target.read_bytes(), b'print(1)')


if __name__ == '__main__':
    unittest.main()
