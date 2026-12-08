# SPDX-License-Identifier: MIT
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from apps.compat import core
from apps.compat.inspect import inspect_file


class RouteGuidanceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def file(self, name, content):
        path = self.root / name
        path.write_bytes(content)
        return str(path)

    def pe(self, name="app.exe"):
        head = bytearray(88)
        head[:2] = b"MZ"
        struct.pack_into("<I", head, 60, 64)
        head[64:68] = b"PE\0\0"
        struct.pack_into("<H", head, 68, 0x8664)
        return self.file(name, head)

    def elf(self):
        head = bytearray(64)
        head[:6] = b"\x7fELF\x02\x01"
        struct.pack_into("<H", head, 18, 62)
        return self.file("binary", head)

    def route(self, path, commands=(), host="x86_64"):
        with patch("apps.compat.inspect.platform.machine", return_value=host), \
                patch("apps.compat.core.subprocess.run") as run:
            result = core.routes(path, lookup=lambda name: "/usr/bin/" + name if name in commands else None)
        run.assert_not_called()
        return result

    def test_pe_does_not_recommend_other_runtime_just_because_installed(self):
        result = self.route(self.pe(), ("mono", "dosbox"))
        self.assertEqual(result["auto_engine"], "wine")
        suggestion = result["recommendation"]
        self.assertEqual(suggestion["engine"], "wine")
        self.assertEqual(suggestion["basis"], "header-hint")
        self.assertEqual(suggestion["status"], "command-missing")
        self.assertTrue(suggestion["requires_prefix"])

    def test_ambiguous_mz_and_mismatched_suffix_do_not_recommend(self):
        for path in (self.file("dos.exe", b"MZ"), self.pe("fake.apk"),
                     self.file("fake.swf", b"not flash"), self.file("fake.wasm", b"not wasm"),
                     self.file("fake.apk", b"not apk")):
            with self.subTest(path=path):
                self.assertIsNone(self.route(path, ("wine", "waydroid", "ruffle", "wasmtime"))["recommendation"]["engine"])

    def test_apk_suggestion_is_install_not_launch(self):
        path = self.root / "app.apk"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"fixture")
        suggestion = self.route(str(path), ("waydroid",))["recommendation"]
        self.assertEqual(suggestion["engine"], "apk")
        self.assertEqual(suggestion["operation"], "install")
        self.assertEqual(suggestion["basis"], "header-hint")

    def test_swf_and_wasm_header_hints_are_not_execution_evidence(self):
        cases = (("game.swf", b"FWS\x09\x08\x00\x00\x00", "flash-swf", "ruffle"),
                 ("tool.wasm", b"\x00asm\x01\x00\x00\x00", "wasm-module", "wasmtime"))
        for name, header, kind, engine in cases:
            with self.subTest(engine=engine):
                path = self.file(name, header)
                self.assertEqual(inspect_file(path)["format"], kind)
                result = self.route(path, (engine,))
                self.assertEqual(result["recommendation"]["engine"], engine)
                self.assertEqual(result["recommendation"]["basis"], "header-hint")
                self.assertIsNone(result["auto_engine"])
                self.assertEqual(result["verification"], "hints-only")

    def test_cross_architecture_prefers_matching_qemu_not_arbitrary_fallback(self):
        path = self.elf()
        self.assertIsNone(self.route(path, ("qemu-x86_64", "box64"))["recommendation"]["engine"])
        suggestion = self.route(path, ("qemu-x86_64", "box64", "FEXInterpreter"), "aarch64")["recommendation"]
        self.assertEqual(suggestion["engine"], "qemu-x86_64")
        self.assertEqual(suggestion["basis"], "cpu-header-hint")
        suggestion = self.route(path, ("box64",), "aarch64")["recommendation"]
        self.assertEqual(suggestion["engine"], "box64")
        self.assertIsNone(self.route(path, ("box64", "FEXInterpreter"), "aarch64")["recommendation"]["engine"])

    def test_unique_script_suffix_is_only_a_weak_hint(self):
        result = self.route(self.file("script.rb", b"puts 1"), ("ruby",))
        suggestion = result["recommendation"]
        self.assertEqual(suggestion["engine"], "ruby")
        self.assertEqual(suggestion["basis"], "extension-hint")
        self.assertIsNone(result["auto_engine"])
        self.assertIsNone(self.route(self.pe("fake.rb"), ("ruby",))["recommendation"]["engine"])

    def test_appimage_requires_executable_permission(self):
        path = Path(self.file("app.AppImage", b"\x7fELF\x02\x01\x00\x00AI\x02\x00" + b"\x00" * 52))
        suggestion = self.route(str(path))["recommendation"]
        self.assertEqual(suggestion["engine"], "appimage")
        self.assertEqual(suggestion["status"], "file-required")
        self.assertEqual(suggestion["reason"], "executable-permission-required")
        path.chmod(0o700)
        self.assertEqual(self.route(str(path))["recommendation"]["reason"], "format-match")


if __name__ == "__main__":
    unittest.main()
