# SPDX-License-Identifier: MIT
"""Header fixtures, offline copy and plan tests: never boot a guest."""
import fcntl
import json
import os
from pathlib import Path
import struct
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.vm import VMRequest, make_vm_plan, create_disk, copy_disk
from apps.compat.vm_profiles import VMProfiles
from apps.compat.qcow import qcow_size


def image(path, **fields):
    # Minimal v3 header fixture; this is NOT a bootable image.
    data = bytearray(4 * 65536)
    struct.pack_into(">4sIQIIQIIQQIIQQQQII", data, 0, b"QFI\xfb", 3,
                     0, 0, 16, 1024**3, 0, 2, 3 * 65536,
                     65536, 1, 0, 0, 0, 0, 0, 4, 104)
    for offset, value in fields.items():
        data[int(offset):int(offset)+len(value)] = value
    path.write_bytes(data)
    path.chmod(0o600)
    return path


class QcowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.disk = image(self.root / "guest.qcow2")
        self.binary = self.root / "qemu"
        self.binary.write_bytes(b"fixture")
        self.binary.chmod(0o700)
        self.request = VMRequest(str(self.disk), "", 2048, 2, "tcg", True)

    def plan(self, request=None):
        return make_vm_plan(request or self.request, lookup=lambda _: str(self.binary),
                            machine="x86_64", kvm_check=lambda: False)

    def test_standalone_header_and_explicit_driver(self):
        with self.disk.open("rb") as stream:
            self.assertEqual(qcow_size(stream.fileno()), 1024**3)
        plan = self.plan()
        block = json.loads(plan.argv[plan.argv.index("-blockdev") + 1])
        self.assertEqual(block["driver"], "qcow2")
        self.assertEqual(block["file"]["filename"], "/dev/fdset/1")
        self.assertIsNone(block["backing"])
        self.assertFalse(block["read-only"])

    def test_reject_unsafe_headers(self):
        for offset, value in ((8, struct.pack(">Q", 128)), (20, struct.pack(">I", 30)),
                              (32, struct.pack(">I", 2)), (60, struct.pack(">I", 1)),
                              (72, struct.pack(">Q", 4)), (80, struct.pack(">Q", 1)),
                              (88, struct.pack(">Q", 2)), (104, struct.pack(">II", 0x44415441, 4))):
            with self.subTest(offset=offset):
                image(self.disk, **{str(offset): value})
                with self.assertRaises(ValueError):
                    self.plan()

    def test_profile_allows_container_growth_but_not_replacement(self):
        store = VMProfiles(self.root / "profiles", planner=self.plan)
        row = store.add("QCOW2", self.request)
        first = store.plan(row["id"])
        with self.disk.open("ab") as stream:
            stream.write(bytes(65536))
        self.assertNotEqual(first.identities, store.plan(row["id"]).identities)
        self.disk.rename(self.root / "old.qcow2")
        image(self.disk)
        with self.assertRaises(ValueError):
            store.plan(row["id"])

    def test_create_and_copy_are_exclusive_and_use_explicit_format(self):
        target = self.root / "new.qcow2"
        backup = self.root / "backup.qcow2"
        calls = []
        def tool(argv, **kwargs):
            calls.append(argv)
            self.assertFalse(kwargs["shell"])
            image(Path(kwargs["cwd"]) / "image")
            return type("Result", (), {"returncode": 0})()
        with patch("apps.compat.vm.os.geteuid", return_value=1000), patch(
                "apps.compat.qcow.command", return_value=str(self.binary)), patch(
                "apps.compat.qcow.subprocess.run", side_effect=tool):
            self.assertEqual(create_disk(str(target), 1)["format"], "qcow2")
            self.assertEqual(copy_disk(str(self.disk), str(backup))["format"], "qcow2")
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(backup.read_bytes(), self.disk.read_bytes())
            with self.assertRaises(ValueError):
                copy_disk(str(self.disk), str(backup))
            self.assertEqual(len(calls), 2)
            self.assertIn("create", calls[0])
            self.assertIn("convert", calls[1])
            self.assertIn("qcow2", calls[1])
            self.assertFalse(any(arg == "-U" for arg in calls[1]))

    def test_mutated_source_prevents_publication(self):
        target = self.root / "copy.qcow2"
        def mutate(argv, **kwargs):
            image(Path(kwargs["cwd"]) / "image")
            with self.disk.open("ab") as stream:
                stream.write(bytes(65536))
            return type("Result", (), {"returncode": 0})()
        with patch("apps.compat.vm.os.geteuid", return_value=1000), patch(
                "apps.compat.qcow.command", return_value=str(self.binary)), patch(
                "apps.compat.qcow.subprocess.run", side_effect=mutate):
            with self.assertRaises(ValueError):
                copy_disk(str(self.disk), str(target))
        self.assertFalse(target.exists())
        self.assertFalse(list(self.root.glob(".mallow-image-*")))

    @unittest.skipUnless(shutil.which("qemu-img") and shutil.which("qemu-io"), "qemu image tools not installed")
    def test_real_qemu_img_create_and_convert(self):
        source = self.root / "real.qcow2"
        target = self.root / "real-copy.qcow2"
        with patch("apps.compat.vm.os.geteuid", return_value=1000):
            create_disk(str(source), 1)
            written = subprocess.run(["qemu-io", "-f", "qcow2", "-c", "write -P 0x5a 0 64k", str(source)],
                                     capture_output=True, timeout=30)
            self.assertEqual(written.returncode, 0, written.stderr)
            copy_disk(str(source), str(target))
        for path in (source, target):
            with path.open("rb") as stream:
                self.assertEqual(qcow_size(stream.fileno()), 1024**3)
            info = subprocess.run(["qemu-img", "check", "-f", "qcow2", str(path)],
                                  capture_output=True, timeout=30)
            self.assertEqual(info.returncode, 0, info.stderr)
        comparison = subprocess.run(["qemu-img", "compare", "-f", "qcow2", "-F", "qcow2",
                                     str(source), str(target)], capture_output=True, timeout=30)
        self.assertEqual(comparison.returncode, 0, comparison.stderr)

    def test_busy_source_and_failed_copy_never_publish(self):
        target = self.root / "backup.qcow2"
        with self.disk.open("r+b") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch("apps.compat.vm.os.geteuid", return_value=1000), patch(
                    "apps.compat.qcow.subprocess.run") as run:
                with self.assertRaises(ValueError):
                    copy_disk(str(self.disk), str(target))
                run.assert_not_called()
        def fail(argv, **kwargs):
            image(Path(kwargs["cwd"]) / "image")
            return type("Result", (), {"returncode": 1})()
        with patch("apps.compat.vm.os.geteuid", return_value=1000), patch(
                "apps.compat.qcow.command", return_value=str(self.binary)), patch(
                "apps.compat.qcow.subprocess.run", side_effect=fail):
            with self.assertRaises(ValueError):
                copy_disk(str(self.disk), str(target))
        self.assertFalse(target.exists())
        self.assertTrue(self.disk.exists())


if __name__ == "__main__":
    unittest.main()
