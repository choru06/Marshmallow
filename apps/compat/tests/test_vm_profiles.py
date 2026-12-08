# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.vm import VMRequest, make_vm_plan
from apps.compat.vm_profiles import VMProfiles


class VMProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.disk = self.root / "guest.raw"
        self.disk.write_bytes(bytes(1024 * 1024))
        self.disk.chmod(0o600)
        self.iso = self.root / "guest.iso"
        self.iso.write_bytes(bytes(4096))
        self.binary = self.root / "qemu"
        self.binary.write_bytes(b"fixture")
        self.binary.chmod(0o700)
        self.store = VMProfiles(self.root / "profiles", planner=lambda req: make_vm_plan(
            req, lookup=lambda _: str(self.binary), machine="x86_64", kvm_check=lambda: False))
        self.request = VMRequest(str(self.disk), str(self.iso), 2048, 2, "tcg", True)

    def test_save_reopen_and_guest_writes(self):
        with patch("apps.compat.vm.subprocess.run") as run:
            row = self.store.add("Guest", self.request)
            self.assertEqual(self.store.list()["profiles"], [row])
            self.assertEqual(self.store.plan(row["id"]).request, self.request)
            with self.disk.open("r+b") as f:
                f.write(b"guest data")
            self.assertEqual(self.store.plan(row["id"]).request, self.request)
            run.assert_not_called()

    def test_replaced_disk_and_changed_iso_rejected(self):
        row = self.store.add("Guest", self.request)
        old = self.root / "old.raw"
        self.disk.rename(old)
        self.disk.write_bytes(bytes(1024 * 1024))
        self.disk.chmod(0o600)
        with self.assertRaises(ValueError):
            self.store.plan(row["id"])
        self.disk.unlink()
        old.rename(self.disk)
        self.iso.write_bytes(bytes(8192))
        with self.assertRaises(ValueError):
            self.store.plan(row["id"])

    def test_remove_keeps_media_and_corrupt_record(self):
        row = self.store.add("Guest", self.request)
        other = self.store.add("Other", self.request)
        path = self.store.root / (other["id"] + ".json")
        path.write_text("{}")
        self.assertEqual(self.store.list()["invalid_count"], 1)
        with self.assertRaises(ValueError):
            self.store.remove(other["id"])
        self.assertTrue(path.exists())
        self.assertTrue(self.store.remove(row["id"])["removed"])
        self.assertTrue(self.disk.exists())
        self.assertTrue(self.iso.exists())
        with self.assertRaises(ValueError):
            self.store.plan(row["id"])

    def test_reject_id_escape_and_symlink_record(self):
        with self.assertRaises(ValueError):
            self.store.plan("../guest")
        row = self.store.add("Guest", self.request)
        path = self.store.root / (row["id"] + ".json")
        path.unlink()
        path.symlink_to(self.iso)
        self.assertEqual(self.store.list()["invalid_count"], 1)
        with self.assertRaises(ValueError):
            self.store.remove(row["id"])
        self.assertTrue(path.is_symlink())

    def test_detach_install_iso_without_modifying_old_profile(self):
        row = self.store.add("Installer", self.request)
        installed = VMRequest(str(self.disk), "", 2048, 2, "tcg", True)
        new = self.store.add("Installed", installed)
        self.assertEqual(self.store.plan(new["id"]).request.iso, "")
        self.assertEqual(self.store.plan(row["id"]).request.iso, str(self.iso))

    def test_approval_requires_fresh_full_fingerprint(self):
        row = self.store.add("Guest", self.request)
        first = self.store.plan(row["id"])
        before = self.disk.stat()
        with self.disk.open("r+b") as f:
            f.write(b"changed data")
        os.utime(self.disk, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
        next_plan = self.store.plan(row["id"])
        self.assertNotEqual(first.identities, next_plan.identities)
        self.assertEqual(first.request, next_plan.request)


if __name__ == "__main__":
    unittest.main()
