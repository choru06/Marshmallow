# SPDX-License-Identifier: MIT
"""VM planner tests use fixtures and never boot a guest."""
import fcntl
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.vm import VMRequest, create_disk, make_vm_plan, execute_vm, vm_payload, run_approved_vm


class VMTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.binary = self.root / "qemu"
        self.binary.write_bytes(b"fixture")
        self.binary.chmod(0o700)
        self.iso = self.root / "install, source.iso"
        self.iso.write_bytes(bytes(4096))
        self.disk = self.root / "disk, target.raw"
        with self.disk.open("wb") as f:
            f.truncate(1024 * 1024)
        self.disk.chmod(0o600)

    def plan(self, **changes):
        values = dict(disk=str(self.disk), iso=str(self.iso), memory_mib=2048,
                      vcpus=2, accelerator="tcg", writable=True)
        values.update(changes)
        return make_vm_plan(VMRequest(**values), lookup=lambda _: str(self.binary),
                            machine="x86_64", kvm_check=lambda: False)

    def test_plan_explicit_raw_and_no_host_integration(self):
        with patch("subprocess.run") as run:
            plan = self.plan()
        run.assert_not_called()
        argv = plan.argv
        self.assertIn("-nodefaults", argv)
        self.assertEqual(argv[argv.index("-nic") + 1], "none")
        self.assertEqual(argv[argv.index("-accel") + 1], "tcg")
        blocks = [json.loads(argv[i + 1]) for i, arg in enumerate(argv) if arg == "-blockdev"]
        self.assertEqual([b["driver"] for b in blocks], ["raw", "raw"])
        self.assertFalse(blocks[0]["read-only"])
        self.assertTrue(blocks[1]["read-only"])
        self.assertEqual(blocks[0]["file"]["filename"], "/dev/fdset/1")
        self.assertEqual(blocks[1]["file"]["filename"], "/dev/fdset/2")
        self.assertNotIn(str(self.disk), argv)

    def test_reject_nonraw_unapproved_write_and_unsafe_media(self):
        alias = self.root / "alias.raw"
        alias.symlink_to(self.disk)
        hard = self.root / "hard.raw"
        os.link(self.disk, hard)
        with self.assertRaises(ValueError):
            self.plan(disk=str(hard))
        hard.unlink()
        fifo = self.root / "pipe.raw"
        os.mkfifo(fifo)
        for changes in ({"writable": False}, {"disk": str(alias)}, {"disk": str(fifo)},
                        {"disk": "relative.raw"}, {"iso": str(self.disk)}, {"disk": "", "iso": ""},
                        {"vcpus": 33}, {"memory_mib": 128}, {"accelerator": "kvm"},
                        {"accelerator": "tcg,kvm"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.plan(**changes)
        self.disk.write_bytes(b"QFI\xfb" + bytes(1024 * 1024 - 4))
        with self.assertRaises(ValueError):
            self.plan()

    def test_kvm_explicit_without_fallback_and_iso_only(self):
        request = VMRequest("", str(self.iso), 1024, 1, "kvm", False)
        plan = make_vm_plan(request, lookup=lambda _: str(self.binary),
                            machine="x86_64", kvm_check=lambda: True)
        self.assertEqual(plan.argv[plan.argv.index("-accel") + 1], "kvm")
        with self.assertRaises(ValueError):
            make_vm_plan(request, lookup=lambda _: str(self.binary),
                         machine="aarch64", kvm_check=lambda: True)

    def test_execute_pins_media_and_rejects_change(self):
        plan = self.plan()
        def check(argv, **kwargs):
            self.assertFalse(kwargs["shell"])
            self.assertEqual(len(kwargs["pass_fds"]), 2)
            disk, iso = kwargs["pass_fds"]
            self.assertEqual(os.fstat(disk).st_ino, self.disk.stat().st_ino)
            self.assertEqual(os.fstat(iso).st_ino, self.iso.stat().st_ino)
            self.assertIn(f"fd={disk},set=1", argv)
            self.assertIn(f"fd={iso},set=2", argv)
            return type("Result", (), {"returncode": 0})()
        with patch("apps.compat.vm.os.geteuid", return_value=1000), patch(
                "apps.compat.vm.subprocess.run", side_effect=check) as run:
            self.assertEqual(execute_vm(plan), 0)
            run.assert_called_once()
            self.disk.write_bytes(bytes(2 * 1024 * 1024))
            with self.assertRaises(ValueError):
                execute_vm(plan)
            run.assert_called_once()

    def test_managed_execution_inherits_only_explicit_qmp_listener(self):
        from apps.compat.qmp import open_channel, monitor_options
        plan = self.plan()
        client, listener = open_channel()
        with client, listener, patch("apps.compat.vm.os.geteuid", return_value=1000), patch(
                "apps.compat.vm.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertEqual(execute_vm(plan, monitor_fd=listener.fileno()), 0)
            argv = run.call_args.args[0]
            for arg in monitor_options(listener.fileno()):
                self.assertIn(arg, argv)
            self.assertIn(listener.fileno(), run.call_args.kwargs["pass_fds"])
            with self.assertRaises(ValueError):
                execute_vm(plan, monitor_fd=client.fileno())
            run.assert_called_once()

    def test_writable_disk_cooperative_lock_refuses_second_invocation(self):
        plan = self.plan()
        with self.disk.open("r+b") as locked:
            fcntl.flock(locked, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch("apps.compat.vm.os.geteuid", return_value=1000), patch(
                    "apps.compat.vm.subprocess.run") as run:
                with self.assertRaises(ValueError):
                    execute_vm(plan)
                run.assert_not_called()

    def test_approved_snapshot_rebuilt_and_root_refused(self):
        plan = self.plan()
        payload = vm_payload(plan)
        with patch("apps.compat.vm.make_vm_plan", return_value=plan), patch(
                "apps.compat.vm.execute_vm", return_value=9) as run:
            self.assertEqual(run_approved_vm(payload), 9)
            data = json.loads(payload)
            data["argv"].append("-enable-kvm")
            with self.assertRaises(ValueError):
                run_approved_vm(json.dumps(data))
            run.assert_called_once()
        with patch("apps.compat.vm.os.geteuid", return_value=0), patch(
                "apps.compat.vm.subprocess.run") as run:
            with self.assertRaises(ValueError):
                execute_vm(plan)
            run.assert_not_called()

    def test_create_sparse_disk_no_overwrite(self):
        path = self.root / "new.raw"
        with patch("apps.compat.vm.os.geteuid", return_value=1000):
            result = create_disk(str(path), 1)
            self.assertEqual(result["size_bytes"], 1024**3)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.stat().st_size, 1024**3)
            with self.assertRaises(ValueError):
                create_disk(str(path), 2)
            self.assertEqual(path.stat().st_size, 1024**3)


if __name__ == "__main__":
    unittest.main()
