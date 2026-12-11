# SPDX-License-Identifier: MIT
"""Offline backup contract with small media and an image-copy fixture."""
from dataclasses import replace
import errno
import os
import time
import fcntl
import json
from pathlib import Path
import tempfile
import shutil
import subprocess
import unittest
from unittest.mock import patch

from apps.compat.vm import VMRequest, make_vm_plan
from apps.compat.vm_profiles import VMProfiles
from apps.compat.vm_backup import backup_vm, restore_vm, read_backup, copy_bytes


class VMBackupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.engine = self.root / "engine"
        self.engine.write_bytes(b"fixture")
        self.engine.chmod(0o700)
        self.disk = self.root / "disk.raw"
        self.disk.write_bytes(bytes(1024 * 1024))
        self.disk.chmod(0o600)
        self.iso = self.root / "install.iso"
        self.iso.write_bytes(bytes(4096))
        self.code = self.root / "code.fd"
        self.code.write_bytes(bytes(1966080))
        self.vars = self.root / "vars.fd"
        self.vars.write_bytes(bytes(131072))
        self.vars.chmod(0o600)
        self.tpm = self.root / "tpm"
        self.tpm.mkdir(mode=0o700)
        (self.tpm / "tpm2-00.permall").write_bytes(b"state")
        self.store = VMProfiles(self.root / "profiles", planner=lambda req: make_vm_plan(
            req, lookup=lambda _: str(self.engine), machine="x86_64", kvm_check=lambda: False))
        self.request = VMRequest(str(self.disk), str(self.iso), 2048, 2, "tcg", True,
                                 "uefi", str(self.code), str(self.vars), str(self.tpm))
        self.id = self.store.add("Guest", self.request)["id"]
        self.backup = self.root / "backup"
        self.restore = self.root / "restore"
        self.addCleanup(patch.stopall)
        patch("apps.compat.vm_backup.os.geteuid", return_value=1000).start()
        self.copy_patch = patch("apps.compat.vm_backup.copy_pinned_disk", side_effect=self.copy_fixture)
        self.copy_patch.start()

    def copy_fixture(self, source, destination, fd, evidence, *, on_published=None):
        import os
        Path(destination).write_bytes(os.pread(fd, evidence[5], 0))
        Path(destination).chmod(0o600)
        if on_published is not None:
            from apps.compat.identity import file_stamp
            on_published(file_stamp(Path(destination).stat()))

    def test_sparse_media_copy_preserves_contents_and_trailing_hole(self):
        source = self.root / "sparse"
        with source.open("wb") as stream:
            stream.seek(4096)
            stream.write(b"guest")
            stream.truncate(8 * 1024**2)
        with source.open("rb") as stream:
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                copy_bytes(stream.fileno(), source.stat().st_size, directory,
                           "sparse-copy", time.monotonic() + 10)
                with patch("apps.compat.vm_backup.os.lseek", side_effect=OSError(errno.EINVAL, "unsupported")):
                    copy_bytes(stream.fileno(), source.stat().st_size, directory,
                               "dense-copy", time.monotonic() + 10)
            finally:
                os.close(directory)
        self.assertEqual((self.root / "sparse-copy").read_bytes(), source.read_bytes())
        self.assertEqual((self.root / "dense-copy").read_bytes(), source.read_bytes())

    def test_seek_hole_enxio_never_discards_known_data(self):
        source = self.root / "hole-source"
        with source.open("wb") as stream:
            stream.seek(4096)
            stream.write(b"guest")
            stream.truncate(8192)
        original = os.lseek
        def seek(fd, offset, whence):
            if whence == os.SEEK_DATA:
                return 4096
            if whence == os.SEEK_HOLE:
                raise OSError(errno.ENXIO, "fixture")
            return original(fd, offset, whence)
        with source.open("rb") as stream:
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                with patch("apps.compat.vm_backup.os.lseek", side_effect=seek):
                    copy_bytes(stream.fileno(), 8192, directory, "hole-copy", time.monotonic() + 10)
            finally:
                os.close(directory)
        self.assertEqual((self.root / "hole-copy").read_bytes(), source.read_bytes())

    def test_known_extents_skip_holes_without_reading_them(self):
        source = self.root / "extent-source"
        size = 8 * 1024**2
        with source.open("wb") as stream:
            stream.seek(4096)
            stream.write(b"x" * 4096)
            stream.truncate(size)
        original = os.lseek
        def seek(fd, offset, whence):
            if whence == os.SEEK_DATA:
                if offset >= 8192:
                    raise OSError(errno.ENXIO, "end")
                return 4096
            if whence == os.SEEK_HOLE:
                return 8192
            return original(fd, offset, whence)
        with source.open("rb") as stream:
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                with patch("apps.compat.vm_backup.os.lseek", side_effect=seek), patch(
                        "apps.compat.vm_backup.os.pread", wraps=os.pread) as read:
                    copy_bytes(stream.fileno(), size, directory, "extent-copy", time.monotonic() + 10)
                    read.assert_called_once_with(stream.fileno(), 4096, 4096)
            finally:
                os.close(directory)
        self.assertEqual((self.root / "extent-copy").read_bytes(), source.read_bytes())

    def test_backup_and_restore_all_components_without_launch(self):
        with patch("apps.compat.vm.subprocess.run") as run:
            result = backup_vm(self.id, str(self.backup), offline=True, store=self.store)
            self.assertEqual(result["status"], "backup-created")
            req = read_backup(str(self.backup))
            self.assertEqual(Path(req.disk).read_bytes(), self.disk.read_bytes())
            self.assertEqual(Path(req.iso).read_bytes(), self.iso.read_bytes())
            self.assertEqual(Path(req.firmware_code).read_bytes(), self.code.read_bytes())
            self.assertEqual(Path(req.firmware_vars).read_bytes(), self.vars.read_bytes())
            self.assertEqual((Path(req.tpm_state) / "tpm2-00.permall").read_bytes(), b"state")
            restored = restore_vm(str(self.backup), str(self.restore), "Recovered", offline=True, store=self.store)
            self.assertEqual(restored["status"], "profile-restored")
            self.assertNotEqual(restored["profile"]["id"], self.id)
            saved = self.store.plan(restored["profile"]["id"]).request
            self.assertEqual(Path(saved.disk).parent, self.restore)
            self.assertEqual(Path(saved.tpm_state).parent, self.restore)
            self.assertEqual(self.store.plan(self.id).request, self.request)
            self.assertTrue((self.backup / "manifest.json").is_file())
            run.assert_not_called()

    def test_requires_offline_and_never_overwrites(self):
        with self.assertRaises(ValueError):
            backup_vm(self.id, str(self.backup), offline=False, store=self.store)
        self.assertFalse(self.backup.exists())
        self.backup.mkdir()
        (self.backup / "keep").write_text("original")
        with self.assertRaises(ValueError):
            backup_vm(self.id, str(self.backup), offline=True, store=self.store)
        self.assertEqual((self.backup / "keep").read_text(), "original")

    def test_busy_nvram_prevents_backup_before_disk_copy(self):
        with self.vars.open("r+b") as fd, patch("apps.compat.vm_backup.copy_pinned_disk") as copy:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(ValueError):
                backup_vm(self.id, str(self.backup), offline=True, store=self.store)
            copy.assert_not_called()
        self.assertFalse((self.backup / "manifest.json").exists())

    def test_failed_copy_is_not_a_valid_backup(self):
        with patch("apps.compat.vm_backup.copy_pinned_disk", side_effect=ValueError("fixture")):
            with self.assertRaises(ValueError):
                backup_vm(self.id, str(self.backup), offline=True, store=self.store)
        self.assertFalse((self.backup / "manifest.json").exists())
        with self.assertRaises(ValueError):
            read_backup(str(self.backup))

    def test_manifest_cannot_reference_external_media(self):
        backup_vm(self.id, str(self.backup), offline=True, store=self.store)
        manifest = self.backup / "manifest.json"
        data = json.loads(manifest.read_text())
        data["request"]["disk"] = "../disk.raw"
        manifest.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            restore_vm(str(self.backup), str(self.restore), "Recovered", offline=True, store=self.store)
        self.assertFalse(self.restore.exists())

    def test_unexpected_manifest_entry_and_symlink_are_rejected(self):
        backup_vm(self.id, str(self.backup), offline=True, store=self.store)
        unexpected = self.backup / "extra"
        unexpected.touch()
        with self.assertRaises(ValueError):
            read_backup(str(self.backup))
        unexpected.unlink()
        manifest = self.backup / "manifest.json"
        original = self.root / "manifest.json"
        manifest.rename(original)
        manifest.symlink_to(original)
        with self.assertRaises(ValueError):
            read_backup(str(self.backup))

    @unittest.skipUnless(shutil.which("qemu-img"), "qemu-img not installed")
    def test_real_image_full_backup_roundtrip(self):
        self.copy_patch.stop()
        with self.disk.open("r+b") as stream:
            stream.seek(4096)
            stream.write(b"guest disk data")
        backup_vm(self.id, str(self.backup), offline=True, store=self.store)
        result = restore_vm(str(self.backup), str(self.restore), "Recovered", offline=True, store=self.store)
        restored = self.store.plan(result["profile"]["id"]).request
        compare = subprocess.run(["qemu-img", "compare", "-f", "raw", "-F", "raw",
                                  str(self.disk), restored.disk], capture_output=True, timeout=30)
        self.assertEqual(compare.returncode, 0, compare.stderr)
        self.assertEqual(Path(restored.firmware_vars).read_bytes(), self.vars.read_bytes())
        self.assertEqual((Path(restored.tpm_state) / "tpm2-00.permall").read_bytes(), b"state")
        self.assertEqual(Path(restored.iso).read_bytes(), self.iso.read_bytes())

    def test_reject_copy_inside_tpm_and_restore_inside_backup(self):
        with self.assertRaises(ValueError):
            backup_vm(self.id, str(self.tpm / "nested"), offline=True, store=self.store)
        self.assertFalse((self.tpm / "nested").exists())
        backup_vm(self.id, str(self.backup), offline=True, store=self.store)
        with self.assertRaises(ValueError):
            restore_vm(str(self.backup), str(self.backup / "nested"), "Recovered", offline=True, store=self.store)
        self.assertFalse((self.backup / "nested").exists())


if __name__ == "__main__":
    unittest.main()
