# SPDX-License-Identifier: MIT
import contextlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from apps.compat import core
from apps.compat.__main__ import main
from apps.compat.catalog import Catalog
from apps.compat.inspect import inspect_file


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prefix = self.root / "prefix"
        self.prefix.mkdir(mode=0o700)
        self.binary = self.file("engine", b"mock")
        self.binary.chmod(0o700)
        self.store = Catalog(self.root / "registry", planner=self.plan)

    def file(self, name, content):
        path = self.root / name
        path.write_bytes(content)
        return path

    def plan(self, engine, target, prefix=None):
        return core.make_plan(engine, str(target), prefix, lookup=lambda _: str(self.binary))

    def pe(self, name="app.exe", machine=0x8664):
        head = bytearray(88)
        head[:2] = b"MZ"
        struct.pack_into("<I", head, 60, 64)
        head[64:68] = b"PE\0\0"
        struct.pack_into("<H", head, 68, machine)
        return self.file(name, head)


class InspectTests(Fixture):
    def test_pe_and_misleading_extension(self):
        path = self.pe("wrong.apk")
        result = inspect_file(str(path), "aarch64")
        self.assertEqual(result["format"], "windows-pe")
        self.assertEqual(result["architecture"], "x86_64")
        self.assertEqual(result["architecture_relation"], "different-architecture")
        self.assertFalse(result["extension_matches"])
        self.assertEqual(result["verification"], "header-hints-only")

    def test_mz_not_assumed_to_be_windows(self):
        self.assertEqual(inspect_file(str(self.file("dos.exe", b"MZ")))["format"], "mz-unclassified")
        path = self.pe()
        head = bytearray(path.read_bytes())
        struct.pack_into("<I", head, 60, 0xffffffff)
        path.write_bytes(head)
        self.assertIsNone(inspect_file(str(path))["engine_candidate"])

    def test_appimage_architecture(self):
        header = bytearray(64)
        header[:6] = b"\x7fELF\x02\x01"
        header[8:11] = b"AI\x02"
        struct.pack_into("<H", header, 18, 183)
        result = inspect_file(str(self.file("app.AppImage", header)), "arm64")
        self.assertEqual(result["format"], "appimage")
        self.assertEqual(result["architecture_relation"], "same-architecture")

    def test_compound_file_not_claimed_to_be_valid_msi(self):
        result = inspect_file(str(self.file("setup.msi", bytes.fromhex("d0cf11e0a1b11ae1"))))
        self.assertEqual(result["format"], "compound-file")
        self.assertEqual(result["engine_candidate"], "wine")

    def test_apk_metadata_only(self):
        path = self.root / "app.apk"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"not a real manifest")
            archive.writestr("lib/arm64-v8a/libfoo.so", b"not a real library")
            archive.writestr("lib/x86_64/libbar.so", b"")
        with patch("zipfile.ZipFile.open", side_effect=AssertionError("no extraction")):
            result = inspect_file(str(path))
        self.assertEqual(result["format"], "apk-candidate")
        self.assertEqual(result["android_native_abis"], ["arm64-v8a", "x86_64"])

    def test_invalid_apk_and_limits(self):
        path = self.root / "app.apk"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("other.txt", "test")
        self.assertIsNone(inspect_file(str(path))["engine_candidate"])
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("AndroidManifest.xml", "test")
        with patch("apps.compat.inspect.MAX_CENTRAL", 1):
            self.assertIsNone(inspect_file(str(path))["engine_candidate"])

    def test_zip64_like_and_malformed_central(self):
        path = self.root / "app.apk"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("AndroidManifest.xml", "test")
        raw = bytearray(path.read_bytes())
        index = raw.index(b"PK\x01\x02")
        struct.pack_into("<H", raw, index + 28, 65535)
        path.write_bytes(raw)
        self.assertIsNone(inspect_file(str(path))["engine_candidate"])

    def test_fifo_and_cli_no_run(self):
        fifo = self.root / "pipe.exe"
        os.mkfifo(fifo)
        with self.assertRaises(core.CompatError):
            inspect_file(str(fifo))
        with patch("apps.compat.__main__.execute") as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["inspect", str(self.pe())]), 0)
        run.assert_not_called()


class IdentityTests(Fixture):
    def test_file_replacement_blocks_execute(self):
        target = self.pe()
        plan = self.plan("wine", target, str(self.prefix))
        target.rename(target.with_name("retired-" + target.name))
        self.pe()
        with patch("apps.compat.core.os.geteuid", return_value=1000), patch("apps.compat.core.subprocess.run") as run:
            with self.assertRaises(core.CompatError):
                core.execute(plan)
            run.assert_not_called()

    def test_engine_replacement_blocks_execute(self):
        plan = self.plan("steam", "123")
        self.binary.write_bytes(b"changed")
        with patch("apps.compat.core.os.geteuid", return_value=1000), patch("apps.compat.core.subprocess.run") as run:
            with self.assertRaises(core.CompatError):
                core.execute(plan)
            run.assert_not_called()

    def test_prefix_mutation_and_normal_contents(self):
        plan = self.plan("wine", self.pe(), str(self.prefix))
        (self.prefix / "data").write_text("normal app data")
        core.validate_plan_identity(plan)
        self.prefix.chmod(0o777)
        with self.assertRaises(core.CompatError):
            core.validate_plan_identity(plan)


class CatalogTests(Fixture):
    def test_list_no_write(self):
        self.assertEqual(self.store.list(), {"apps": [], "invalid_count": 0})
        self.assertFalse(self.store.root.exists())

    def test_registration_roundtrip_and_metadata_only_remove(self):
        target = self.pe("한글 ; app.exe")
        with patch("apps.compat.core.subprocess.run") as run:
            added = self.store.add("내 앱", "auto", str(target), str(self.prefix))
            self.assertEqual(self.store.list()["apps"], [added])
            app_id = added["id"]
            self.assertEqual(self.store.plan(app_id).argv[-1], str(target))
            self.assertEqual(self.store.remove(app_id)["app_data_removed"], False)
            self.assertEqual(self.store.list()["apps"], [])
        run.assert_not_called()
        self.assertTrue(target.exists())
        self.assertTrue(self.prefix.exists())

    def test_diagnose_registered_app_without_engine_and_reject_changed_target(self):
        target = self.pe()
        app_id = self.store.add("App", "wine", str(target), str(self.prefix))["id"]
        with patch("apps.compat.core.subprocess.run") as run:
            result = self.store.diagnose(app_id, lookup=lambda _: None)
            self.assertEqual(result["preparation"]["status"], "command-missing")
            self.assertEqual(result["inspection"]["format"], "windows-pe")
            self.assertEqual(result["inspection"]["dependencies"]["status"], "unavailable")
            target.write_bytes(b"changed")
            with self.assertRaises(core.CompatError):
                self.store.diagnose(app_id, lookup=lambda _: None)
            run.assert_not_called()

    def test_diagnose_package_registration_reads_but_does_not_launch(self):
        app_id = self.store.add("Android", "android", "com.example.app")["id"]
        with patch("apps.compat.package_readiness.readiness", return_value={"engine": "android", "status": "reported-app"}) as read:
            with patch("apps.compat.core.subprocess.run") as run:
                result = self.store.diagnose(app_id, lookup=lambda _: None)
                run.assert_not_called()
            self.assertEqual(result["package_readiness"]["status"], "reported-app")
            self.assertEqual(read.call_args.args, ("android", "com.example.app"))
        with patch("apps.compat.package_readiness.readiness") as read:
            self.store.list()
            self.store.plan(app_id)
            read.assert_not_called()

    def test_diagnose_scoped_registration_without_entering_guest(self):
        app_id = self.store.add("Editor", "distrobox", "dev/editor")["id"]
        with patch("apps.compat.scoped_inventory.diagnose_scope", return_value={
                "engine": "distrobox", "status": "scope-reported-command-unchecked"}) as read:
            with patch("apps.compat.core.subprocess.run") as run:
                result = self.store.diagnose(app_id, lookup=lambda _: None)
                run.assert_not_called()
            self.assertEqual(result["scoped_inventory"]["status"], "scope-reported-command-unchecked")
            self.assertEqual(read.call_args.args, ("distrobox", "dev/editor"))
        with patch("apps.compat.scoped_inventory.diagnose_scope") as read:
            self.store.list()
            self.store.plan(app_id)
            read.assert_not_called()

    def test_diagnose_native_library_metadata_only_on_explicit_query(self):
        from apps.compat.tests.test_elf_launch import elf
        import platform
        from apps.compat.elf_launch import NATIVE
        if NATIVE.get(platform.machine().lower()) != (62, 64, "little"):
            self.skipTest("x86-64 fixture")
        target = self.root / "native.elf"
        target.write_bytes(elf())
        target.chmod(0o700)
        app_id = self.store.add("Native", "native-elf", str(target))["id"]
        with patch("apps.compat.elf_libraries.library_report", return_value={"status": "observed"}) as read:
            self.store.list()
            self.store.plan(app_id)
            read.assert_not_called()
            result = self.store.diagnose(app_id, lookup=lambda _: None)
            self.assertEqual(result["elf_libraries"]["status"], "observed")
            read.assert_called_once_with(str(target), sysroot=None)

    def test_diagnose_id_registration_without_file(self):
        app_id = self.store.add("Steam", "steam", "123")["id"]
        result = self.store.diagnose(app_id, lookup=lambda _: None)
        self.assertIsNone(result["inspection"])
        self.assertEqual(result["engine"], "steam")
        self.assertEqual(result["verification"], "hints-only")

    def test_modified_file_requires_registration(self):
        target = self.pe()
        app_id = self.store.add("App", "wine", str(target), str(self.prefix))["id"]
        target.write_bytes(b"modified")
        with self.assertRaises(core.CompatError):
            self.store.plan(app_id)

    def test_prefix_replacement_requires_registration(self):
        target = self.pe()
        app_id = self.store.add("App", "wine", str(target), str(self.prefix))["id"]
        self.prefix.rename(self.root / "old-prefix")
        self.prefix.mkdir(mode=0o700)
        with self.assertRaises(core.CompatError):
            self.store.plan(app_id)

    def test_install_operations_not_registered(self):
        for engine, name in [("apk", "file.apk"), ("wine", "setup.msi")]:
            with self.subTest(engine=engine), self.assertRaises(core.CompatError):
                self.store.add("Installer", engine, str(self.file(name, b"test")),
                               str(self.prefix) if engine == "wine" else None)
        self.assertFalse(self.store.root.exists())

    def test_corrupt_symlink_and_invalid_id(self):
        good = self.store.add("Steam", "steam", "123")
        bad_id = "0" * 32
        bad_path = self.store.root / (bad_id + ".json")
        bad_path.symlink_to(self.binary)
        self.assertEqual(self.store.list(), {"apps": [good], "invalid_count": 1})
        for app_id in (bad_id, "../outside"):
            with self.assertRaises(core.CompatError):
                self.store.remove(app_id)
        self.assertTrue(self.binary.exists())

    def test_shared_root_and_symlink_rejected(self):
        self.store.root.mkdir(mode=0o755)
        self.store.root.chmod(0o755)
        with self.assertRaises(core.CompatError):
            self.store.list()
        self.store.root.rmdir()
        self.store.root.symlink_to(self.root)
        with self.assertRaises(core.CompatError):
            self.store.add("Steam", "steam", "123")

    def test_multiple_distinct_registrations(self):
        first = self.store.add("Same", "steam", "123")
        second = self.store.add("Same", "steam", "456")
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len(self.store.list()["apps"]), 2)

    def test_cli_catalog_only_run_executes(self):
        app = self.store.add("Steam", "steam", "123")
        with patch("apps.compat.__main__.Catalog", return_value=self.store), \
                patch("apps.compat.__main__.execute", return_value=0) as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["catalog", "list"]), 0)
            self.assertEqual(main(["catalog", "plan", app["id"]]), 0)
            run.assert_not_called()
            self.assertEqual(main(["catalog", "run", app["id"]]), 0)
            run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
