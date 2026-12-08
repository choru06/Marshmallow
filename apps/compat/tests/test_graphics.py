# SPDX-License-Identifier: MIT
import contextlib
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.core import CompatError
from apps.compat import graphics


def fixture(arch="x86_64", dll=True, tag=b"test"):
    machine, magic, optional = (0x8664, 0x20b, 112) if arch == "x86_64" else (0x14c, 0x10b, 96)
    data = bytearray(512)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 64)
    data[64:68] = b"PE\0\0"
    struct.pack_into("<HH", data, 68, machine, 1)
    struct.pack_into("<HHH", data, 84, optional, 0x2002 if dll else 2, magic)
    data[-len(tag):] = tag
    return bytes(data)


class GraphicsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "release"
        self.source.mkdir()
        self.prefix = self.root / "prefix"
        self.prefix.mkdir(mode=0o700)
        self.windows = self.prefix / "drive_c" / "windows"
        self.system32 = self.windows / "system32"
        self.system32.mkdir(parents=True)
        self.syswow64 = self.windows / "syswow64"
        self.syswow64.mkdir()
        for name in ("x32", "x64", "x86"):
            (self.source / name).mkdir()

    def fill(self, family, arch, target=None, tag=b"test"):
        folder = target or self.source / graphics.SOURCE_DIR[family][arch]
        for name in graphics.FAMILIES[family]:
            (folder / name).write_bytes(fixture(arch, tag=tag))

    def inspect(self, family="dxvk", arch="x86_64"):
        return graphics.source_inventory(family, arch, str(self.source))

    def compare(self, family="dxvk", arch="x86_64", layout="wow64"):
        return graphics.compare_libraries(family, arch, str(self.source), str(self.prefix), layout)

    def test_dxvk_source_hash_and_optional_d3d8(self):
        self.fill("dxvk", "x86_64")
        (self.source / "x64" / "d3d8.dll").unlink()
        result = self.inspect()
        self.assertTrue(result["complete_required_hints"])
        self.assertEqual(result["files"]["d3d8.dll"]["status"], "missing")
        self.assertEqual(result["files"]["dxgi.dll"]["sha256"], hashlib.sha256(fixture()).hexdigest())
        self.assertIsNone(result["version"])
        self.assertFalse(result["trusted"])

    def test_x86_layouts(self):
        self.fill("dxvk", "x86")
        self.fill("dxvk", "x86", self.syswow64)
        self.assertTrue(self.compare(arch="x86")["required_files_match_reference"])
        self.assertEqual(self.compare(arch="x86", layout="win32")["files"]["dxgi.dll"]["status"], "missing-at-target")
        self.fill("dxvk", "x86", self.system32)
        self.assertTrue(self.compare(arch="x86", layout="win32")["required_files_match_reference"])
        with self.assertRaises(CompatError):
            self.compare(layout="win32")

    def test_vkd3d_proton_source_and_dxgi_dependency(self):
        self.fill("vkd3d-proton", "x86")
        self.fill("vkd3d-proton", "x86", self.syswow64)
        result = self.compare("vkd3d-proton", "x86")
        self.assertTrue(result["required_files_match_reference"])
        self.assertEqual(result["dxgi_dependency"]["file"]["status"], "missing")
        (self.syswow64 / "dxgi.dll").write_bytes(fixture("x86"))
        result = self.compare("vkd3d-proton", "x86")
        self.assertEqual(result["dxgi_dependency"]["file"]["status"], "pe-dll-hint")
        self.assertFalse(result["dxgi_dependency"]["compatible_dxvk_dxgi_confirmed"])

    def test_different_bytes_and_no_write(self):
        self.fill("dxvk", "x86_64")
        self.fill("dxvk", "x86_64", self.system32, b"diff")
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.system32.iterdir()}
        result = self.compare()
        self.assertEqual(result["files"]["dxgi.dll"]["status"], "different-bytes-observed")
        self.assertFalse(result["safe_to_install"])
        self.assertFalse(result["writes_performed"])
        self.assertEqual(before, {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.system32.iterdir()})

    def test_missing_source_never_claims_match(self):
        self.fill("dxvk", "x86_64", self.system32)
        result = self.compare()
        self.assertFalse(result["source_complete_required_hints"])
        self.assertFalse(result["required_files_match_reference"])
        self.assertEqual(result["files"]["dxgi.dll"]["status"], "source-not-verified")

    def test_non_dll_wrong_arch_and_invalid_header(self):
        folder = self.source / "x64"
        (folder / "d3d9.dll").write_bytes(fixture("x86"))
        (folder / "d3d11.dll").write_bytes(fixture(dll=False))
        (folder / "dxgi.dll").write_bytes(b"MZ")
        result = self.inspect()["files"]
        self.assertEqual(result["d3d9.dll"]["status"], "wrong-architecture")
        self.assertEqual(result["d3d11.dll"]["status"], "not-supported-pe-dll")
        self.assertEqual(result["dxgi.dll"]["status"], "not-supported-pe-dll")
        self.assertIsNone(result["d3d9.dll"]["sha256"])

    def test_pe_optional_header_and_section_bounds(self):
        for offset, value in ((84, 1), (70, 0), (70, 96), (88, 0x10b)):
            data = bytearray(fixture())
            struct.pack_into("<H", data, offset, value)
            (self.source / "x64" / "dxgi.dll").write_bytes(data)
            self.assertEqual(self.inspect()["files"]["dxgi.dll"]["status"], "not-supported-pe-dll")

    def test_symlink_fifo_and_case_collision(self):
        folder = self.source / "x64"
        outside = self.root / "outside"
        outside.write_bytes(fixture())
        (folder / "d3d9.dll").symlink_to(outside)
        os.mkfifo(folder / "d3d11.dll")
        (folder / "DXGI.DLL").write_bytes(fixture())
        self.assertEqual(self.inspect()["files"]["dxgi.dll"]["filename"], "DXGI.DLL")
        (folder / "dxgi.dll").write_bytes(fixture())
        result = self.inspect()["files"]
        self.assertEqual(result["d3d9.dll"]["status"], "symlink-not-followed")
        self.assertEqual(result["d3d11.dll"]["status"], "not-regular")
        self.assertEqual(result["dxgi.dll"]["status"], "ambiguous-case")

    def test_linked_directory_rejected(self):
        (self.source / "x64").rmdir()
        (self.source / "x64").symlink_to(self.system32)
        with self.assertRaises(CompatError):
            self.inspect()
        self.system32.rmdir()
        self.system32.symlink_to(self.source / "x32")
        with self.assertRaises(CompatError):
            graphics.prefix_inventory("dxvk", "x86_64", str(self.prefix), "wow64")

    def test_file_and_directory_limits(self):
        (self.source / "x64" / "dxgi.dll").write_bytes(fixture())
        with patch("apps.compat.graphics.MAX_FILE", 128):
            self.assertEqual(self.inspect()["files"]["dxgi.dll"]["status"], "size-limit")
        (self.source / "x64" / "unrelated").touch()
        with patch("apps.compat.graphics.MAX_ENTRIES", 1), self.assertRaises(CompatError):
            self.inspect()

    def test_prefix_busy_no_inspection(self):
        fd = os.open(self.prefix, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            with self.assertRaises(CompatError):
                graphics.prefix_inventory("dxvk", "x86_64", str(self.prefix), "wow64")
        finally:
            os.close(fd)

    def test_file_changes_while_reading(self):
        path = self.source / "x64" / "dxgi.dll"
        path.write_bytes(fixture())
        original = graphics.os.read
        def change(fd, length):
            data = original(fd, length)
            path.write_bytes(fixture(tag=b"new!") + b"\0")
            return data
        with patch("apps.compat.graphics.os.read", side_effect=change):
            result = self.inspect()["files"]["dxgi.dll"]
        self.assertEqual(result["status"], "changed-during-read")
        self.assertIsNone(result["sha256"])

    def test_directory_replacement_during_scan(self):
        folder = self.source / "x64"
        original = graphics.scan_directory
        def replace(fd, names, arch):
            result = original(fd, names, arch)
            folder.rename(self.source / "old")
            folder.mkdir()
            return result
        with patch("apps.compat.graphics.scan_directory", side_effect=replace), self.assertRaises(CompatError):
            self.inspect()

    def test_install_plan_missing_only_is_advisory(self):
        self.fill("dxvk", "x86_64")
        (self.source / "x64" / "d3d8.dll").unlink()
        result = graphics.install_plan("dxvk", "x86_64", str(self.source), str(self.prefix), "wow64")
        self.assertEqual(result["status"], "review-required")
        self.assertEqual(result["candidate_copy_bytes"], 4 * len(fixture()))
        self.assertEqual(result["actions"][0]["action"], "skip-optional-absent")
        self.assertFalse(result["execution_supported"])
        self.assertEqual(list(self.system32.iterdir()), [])

    def test_install_plan_conflicts_and_no_copy(self):
        self.fill("dxvk", "x86_64")
        self.fill("dxvk", "x86_64", self.system32)
        def plan():
            return graphics.install_plan("dxvk", "x86_64", str(self.source), str(self.prefix), "wow64")
        self.assertEqual(plan()["status"], "no-copy-needed-in-snapshot")
        (self.system32 / "dxgi.dll").write_bytes(fixture(tag=b"diff"))
        (self.source / "x64" / "d3d9.dll").unlink()
        result = plan()
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["blocked_count"], 2)
        actions = {row["dll"]: row["action"] for row in result["actions"]}
        self.assertEqual(actions["dxgi.dll"], "blocked-replacement-needs-backup")
        self.assertEqual(actions["d3d9.dll"], "blocked-source-unknown")

    def test_vkd3d_plan_dependency_never_assumed(self):
        self.fill("vkd3d-proton", "x86_64")
        self.fill("vkd3d-proton", "x86_64", self.system32)
        (self.system32 / "dxgi.dll").write_bytes(fixture())
        result = graphics.install_plan("vkd3d-proton", "x86_64", str(self.source), str(self.prefix), "wow64")
        self.assertEqual(result["status"], "blocked")
        self.assertTrue(result["dependency_unverified"])
        self.assertFalse(result["safe_to_install"])

    def test_cli_read_only_json(self):
        self.fill("dxvk", "x86_64")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = graphics.main(["compare", "dxvk", "--arch", "x86_64", "--source", str(self.source),
                                  "--prefix", str(self.prefix), "--layout", "wow64"])
        self.assertEqual(code, 0)
        self.assertFalse(json.loads(output.getvalue())["writes_performed"])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(graphics.main(["plan", "dxvk", "--arch", "x86_64", "--source", str(self.source),
                                           "--prefix", str(self.prefix), "--layout", "wow64"]), 0)
        self.assertFalse(json.loads(output.getvalue())["execution_supported"])


if __name__ == "__main__":
    unittest.main()
