# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.vm import VMRequest, make_vm_plan, execute_vm
from apps.compat.firmware import create_vars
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


if __name__ == "__main__":
    unittest.main()
