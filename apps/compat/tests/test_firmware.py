# SPDX-License-Identifier: MIT
import fcntl
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.vm import VMRequest, make_vm_plan, execute_vm
from apps.compat.firmware import create_vars, flash_fd
from apps.compat.vm_profiles import VMProfiles


class UEFITests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.code = self.root / "CODE.fd"
        self.code.write_bytes(bytes(1966080))
        self.template = self.root / "template.fd"
        self.template.write_bytes(bytes(131072))
        self.vars = self.root / "guest.fd"
        with patch("apps.compat.firmware.os.geteuid", return_value=1000):
            create_vars(str(self.template), str(self.vars))
        self.iso = self.root / "boot.iso"
        self.iso.write_bytes(bytes(4096))
        self.binary = self.root / "qemu"
        self.binary.write_bytes(b"fixture")
        self.binary.chmod(0o700)

    def request(self, **kw):
        data = dict(disk="", iso=str(self.iso), memory_mib=2048, vcpus=2,
                    accelerator="tcg", writable=False, firmware="uefi",
                    firmware_code=str(self.code), firmware_vars=str(self.vars))
        data.update(kw)
        return VMRequest(**data)

    def plan(self, req):
        return make_vm_plan(req, lookup=lambda _: str(self.binary),
                            machine="x86_64", kvm_check=lambda: False)

    def test_uefi_explicit_pflash_and_legacy_bios(self):
        plan = self.plan(self.request())
        self.assertEqual(plan.argv[plan.argv.index("-machine")+1],
                         "q35,usb=off,pflash0=fwcode,pflash1=fwvars")
        nodes = [json.loads(plan.argv[i+1]) for i, arg in enumerate(plan.argv) if arg == "-blockdev"]
        self.assertEqual([(n["node-name"], n["read-only"]) for n in nodes[-2:]],
                         [("fwcode", True), ("fwvars", False)])
        self.assertEqual(nodes[-1]["file"]["filename"], "/dev/fdset/4")
        self.assertNotIn(str(self.vars), plan.argv)
        self.assertNotIn("-boot", plan.argv)
        self.assertIn("ide-cd,drive=iso,bus=ide.1,unit=0,bootindex=1", plan.argv)
        bios = self.plan(VMRequest("", str(self.iso), 1024, 1, "tcg", False))
        self.assertEqual(bios.argv[bios.argv.index("-machine")+1], "pc,usb=off")

    def test_reject_mismatch_links_and_bios_extra_paths(self):
        alias = self.root / "link.fd"
        alias.symlink_to(self.vars)
        for request in (self.request(firmware_vars=str(alias)),
                        self.request(firmware_vars=str(self.code)),
                        self.request(firmware="bios"),
                        self.request(firmware_vars="")):
            with self.subTest(request=request), self.assertRaises(ValueError):
                self.plan(request)
        self.vars.write_bytes(bytes(65536))
        with self.assertRaises(ValueError):
            self.plan(self.request())

    def test_copy_vars_preserves_template_and_refuses_overwrite(self):
        self.assertEqual(self.vars.read_bytes(), self.template.read_bytes())
        self.assertEqual(self.vars.stat().st_mode & 0o777, 0o600)
        with patch("apps.compat.firmware.os.geteuid", return_value=1000):
            with self.assertRaises(ValueError):
                create_vars(str(self.template), str(self.vars))
        self.assertEqual(self.vars.read_bytes(), self.template.read_bytes())

    def test_copy_rejects_parent_replacement_before_publication(self):
        parent = self.root / "target"
        parent.mkdir()
        old = self.root / "old"
        original = os.fsync
        def swap(fd):
            original(fd)
            if not old.exists():
                parent.rename(old)
                parent.mkdir()
        with patch("apps.compat.firmware.os.geteuid", return_value=1000), patch(
                "apps.compat.firmware.os.fsync", side_effect=swap):
            with self.assertRaises(ValueError):
                create_vars(str(self.template), str(parent / "guest.fd"))
        self.assertEqual(list(parent.iterdir()), [])
        self.assertEqual(list(old.iterdir()), [])

    def test_copy_rejects_template_change_before_publication(self):
        target = self.root / "new.fd"
        original = os.fsync
        def change(fd):
            original(fd)
            self.template.write_bytes(b"x" * 131072)
        with patch("apps.compat.firmware.os.geteuid", return_value=1000), patch(
                "apps.compat.firmware.os.fsync", side_effect=change):
            with self.assertRaises(ValueError):
                create_vars(str(self.template), str(target))
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob(".mallow-vars-*")), [])

    def test_staging_swap_at_link_never_publishes_foreign_inode(self):
        target = self.root / "new.fd"
        moved = self.root / "saved"
        link = os.link
        def replace(src, dst, **kwargs):
            stage = next(self.root.glob(".mallow-vars-*"))
            stage.rename(moved)
            stage.write_bytes(b"foreign")
            return link(src, dst, **kwargs)
        with patch("apps.compat.firmware.os.geteuid", return_value=1000), patch(
                "apps.compat.firmware.os.link", side_effect=replace):
            with self.assertRaises(ValueError):
                create_vars(str(self.template), str(target))
        self.assertEqual(target.read_bytes(), self.template.read_bytes())
        self.assertEqual(moved.read_bytes(), self.template.read_bytes())
        self.assertEqual(next(self.root.glob(".mallow-vars-*")).read_bytes(), b"foreign")

    def test_published_name_swap_at_sync_is_not_success(self):
        target = self.root / "new.fd"
        moved = self.root / "saved"
        sync = os.fsync
        def replace(fd):
            sync(fd)
            if target.exists():
                target.rename(moved)
                target.write_bytes(b"foreign")
        with patch("apps.compat.firmware.os.geteuid", return_value=1000), patch(
                "apps.compat.firmware.os.fsync", side_effect=replace):
            with self.assertRaises(ValueError):
                create_vars(str(self.template), str(target))
        self.assertEqual(target.read_bytes(), b"foreign")
        self.assertEqual(moved.read_bytes(), self.template.read_bytes())

    def test_firmware_snapshot_and_persistent_guest_changes(self):
        store = VMProfiles(self.root / "profiles", planner=self.plan)
        row = store.add("UEFI", self.request())
        first = store.plan(row["id"])
        with self.vars.open("r+b") as stream:
            stream.write(b"guest variables")
        fresh = store.plan(row["id"])
        self.assertNotEqual(first.identities, fresh.identities)
        with patch("apps.compat.vm.os.geteuid", return_value=1000), patch(
                "apps.compat.vm.subprocess.run") as run:
            with self.assertRaises(ValueError):
                execute_vm(first)
            run.assert_not_called()
        self.code.write_bytes(b"changed" + bytes(1966073))
        with self.assertRaises(ValueError):
            store.plan(row["id"])

    def test_legacy_v1_profile_is_not_rewritten(self):
        store = VMProfiles(self.root / "profiles", planner=self.plan)
        req = VMRequest("", str(self.iso), 1024, 1, "tcg", False)
        row = store.add("Legacy", req)
        path = store.root / (row["id"] + ".json")
        data = json.loads(path.read_text())
        data["version"] = 1
        for key in ("code_identity", "vars_identity", "tpm_identity"):
            del data[key]
        for key in ("firmware", "firmware_code", "firmware_vars", "tpm_state"):
            del data["request"][key]
        path.write_text(json.dumps(data))
        before = path.read_bytes()
        self.assertEqual(store.plan(row["id"]).request, req)
        self.assertEqual(store.list()["profiles"][0]["request"]["firmware"], "bios")
        self.assertEqual(path.read_bytes(), before)

    def test_nvram_lock_blocks_second_vm(self):
        plan = self.plan(self.request())
        with self.vars.open("r+b") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch("apps.compat.vm.os.geteuid", return_value=1000), patch(
                    "apps.compat.vm.subprocess.run") as run:
                with self.assertRaises(ValueError):
                    execute_vm(plan)
                run.assert_not_called()

    def test_uefi_disk_and_iso_boot_order(self):
        disk = self.root / "guest.raw"
        disk.write_bytes(bytes(1024 * 1024))
        disk.chmod(0o600)
        plan = self.plan(self.request(disk=str(disk), writable=True))
        self.assertIn("ide-hd,drive=disk,bus=ide.0,unit=0,bootindex=2", plan.argv)
        self.assertIn("ide-cd,drive=iso,bus=ide.1,unit=0,bootindex=1", plan.argv)
        plan = self.plan(self.request(disk=str(disk), writable=True, iso=""))
        self.assertIn("ide-hd,drive=disk,bus=ide.0,unit=0,bootindex=1", plan.argv)

    def test_execution_pins_three_media(self):
        plan = self.plan(self.request())
        with patch("apps.compat.vm.os.geteuid", return_value=1000), patch(
                "apps.compat.vm.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertEqual(execute_vm(plan), 0)
            args, kwargs = run.call_args
            self.assertEqual(len(kwargs["pass_fds"]), 3)
            for fd, number in zip(kwargs["pass_fds"], (2, 3, 4)):
                self.assertIn(f"fd={fd},set={number}", args[0])


class NVRAMPublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.template = self.root / 'template.fd'
        self.data = b'A' * 131072
        self.template.write_bytes(self.data)
        self.target = self.root / 'new.fd'
        if os.geteuid() == 0:
            uid = patch('apps.compat.firmware.os.geteuid', return_value=1000)
            uid.start()
            self.addCleanup(uid.stop)

    def stage(self):
        return next(self.root.glob('.mallow-vars-*'))

    def edit(self, path):
        info = path.stat()
        with path.open('r+b') as stream:
            stream.write(b'B')
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))

    def test_copy_is_usable_under_restrictive_umask(self):
        old = os.umask(0o777)
        try:
            create_vars(str(self.template), str(self.target))
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o600)
        with flash_fd(str(self.target), writable=True) as (fd, _):
            self.assertEqual(os.pread(fd, len(self.data), 0), self.data)

    def test_edit_at_link_with_restored_mtime_is_not_success(self):
        link = os.link
        def change(*args, **kwargs):
            self.edit(self.stage())
            return link(*args, **kwargs)
        with patch('apps.compat.firmware.os.link', side_effect=change):
            with self.assertRaises(ValueError):
                create_vars(str(self.template), str(self.target))
        self.assertEqual(self.target.read_bytes(), b'B' + self.data[1:])
        self.assertEqual(self.stage().read_bytes(), self.target.read_bytes())

    def test_edit_during_unlink_with_restored_mtime_is_not_success(self):
        unlink = os.unlink
        def change(name, *args, **kwargs):
            if str(name).startswith('.mallow-vars-'):
                self.edit(self.target)
            return unlink(name, *args, **kwargs)
        with patch('apps.compat.firmware.os.unlink', side_effect=change):
            with self.assertRaises(ValueError):
                create_vars(str(self.template), str(self.target))
        self.assertEqual(self.target.read_bytes(), b'B' + self.data[1:])

    def test_same_inode_edit_during_stage_sync_is_preserved(self):
        sync = os.fsync
        def change(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.edit(self.stage())
        with patch('apps.compat.firmware.os.fsync', side_effect=change):
            with self.assertRaises(ValueError):
                create_vars(str(self.template), str(self.target))
        self.assertFalse(self.target.exists())
        self.assertEqual(self.stage().read_bytes(), b'B' + self.data[1:])


if __name__ == "__main__":
    unittest.main()
