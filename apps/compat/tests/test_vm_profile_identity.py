# SPDX-License-Identifier: MIT
"""VM registration reads, plans and removal must use the current registry."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import core
from apps.compat.vm import VMRequest, make_vm_plan
from apps.compat.vm_profiles import VMProfiles


class VMProfileIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.iso = self.root / 'guest.iso'
        self.iso.write_bytes(bytes(4096))
        engine = self.root / 'engine'
        engine.write_bytes(b'fixture')
        engine.chmod(0o700)
        self.request = VMRequest('', str(self.iso), 2048, 2, 'tcg', False)
        self.store = VMProfiles(self.root / 'profiles', planner=lambda req: make_vm_plan(
            req, lookup=lambda _: str(engine), machine='x86_64', kvm_check=lambda: False))
        self.row = self.store.add('Guest', self.request)
        self.id = self.row['id']
        self.path = self.store.root / (self.id + '.json')
        self.raw = self.path.read_bytes()
        self.retired = self.root / 'retired'

    def replace_root(self):
        self.store.root.rename(self.retired)
        self.store.root.mkdir(mode=0o700)
        self.path.write_bytes(self.raw)
        self.path.chmod(0o600)

    def retired_open(self):
        opened = self.store.storage.open_dir

        def swap(*args, **kwargs):
            fd = opened(*args, **kwargs)
            self.replace_root()
            return fd

        return patch.object(self.store.storage, 'open_dir', side_effect=swap)

    def check_preserved(self):
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertEqual((self.retired / self.path.name).read_bytes(), self.raw)
        self.assertTrue(self.iso.exists())

    def test_list_rejects_retired_registry(self):
        with self.retired_open(), self.assertRaises(core.CompatError):
            self.store.list()
        self.check_preserved()

    def test_plan_rejects_retired_registry(self):
        with self.retired_open(), self.assertRaises(core.CompatError):
            self.store.plan(self.id)
        self.check_preserved()

    def test_remove_does_not_modify_retired_registry(self):
        with self.retired_open(), self.assertRaises(core.CompatError):
            self.store.remove(self.id)
        self.check_preserved()

    def test_plan_rejects_equal_record_on_replacement_inode(self):
        planner = self.store.planner

        def swap(req):
            plan = planner(req)
            self.path.rename(self.retired)
            self.path.write_bytes(self.raw)
            self.path.chmod(0o600)
            return plan

        with patch.object(self.store, 'planner', side_effect=swap), self.assertRaises(core.CompatError):
            self.store.plan(self.id)
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertEqual(self.retired.read_bytes(), self.raw)
        self.assertEqual(self.store.plan(self.id).request, self.request)

    def test_read_rejects_path_swap_at_file_observation(self):
        before = self.path.stat()
        fstat = os.fstat
        observed = []

        def swap(fd):
            info = fstat(fd)
            if os.path.samestat(info, before):
                observed.append(True)
                if len(observed) == 2:
                    self.path.rename(self.retired)
                    self.path.write_bytes(self.raw)
                    self.path.chmod(0o600)
            return info

        fd = self.store.storage.open_dir()
        try:
            with patch.object(os, 'fstat', side_effect=swap), self.assertRaises(core.CompatError):
                self.store.read(fd, self.id)
        finally:
            os.close(fd)
        self.assertGreaterEqual(len(observed), 2)
        self.assertEqual(self.retired.read_bytes(), self.raw)
        self.assertEqual(self.path.read_bytes(), self.raw)

    def test_remove_rechecks_root_after_sync(self):
        sync = os.fsync
        replaced = []

        def swap(fd):
            sync(fd)
            if not replaced:
                self.replace_root()
                replaced.append(True)

        with patch.object(os, 'fsync', side_effect=swap), self.assertRaises(core.CompatError):
            self.store.remove(self.id)
        self.assertEqual(replaced, [True])
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertFalse((self.retired / self.path.name).exists())

    def test_normal_read_plan_remove_and_fd_lifetime(self):
        before = len(os.listdir('/proc/self/fd'))
        self.assertEqual(self.store.list(), {'profiles': [self.row], 'invalid_count': 0})
        self.assertEqual(self.store.plan(self.id).request, self.request)
        self.assertTrue(self.store.remove(self.id)['removed'])
        self.assertEqual(self.store.list(), {'profiles': [], 'invalid_count': 0})
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertTrue(self.iso.exists())


if __name__ == '__main__':
    unittest.main()
