# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native.files import scan_directory
from apps.native.files_compat import (compat_candidate, inspect_compat, prepare_compat,
                                      approval_payload, run_approved, apk_readiness, elf_library_readiness)
from apps.native.files_preview import file_identity


class FilesCompatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def file(self, name, data=b"MZ"):
        path = self.root / name
        path.write_bytes(data)
        return path

    def test_scan_marks_compatibility_separately_from_document_open(self):
        exe = self.file("한글 app.EXE")
        jar = self.file("app.jar")
        script = self.file("app.py")
        text = self.file("notes.txt", b"hello")
        binary = self.file("binary")
        link = self.root / "link.exe"
        link.symlink_to(exe)
        fifo = self.root / "pipe.exe"
        os.mkfifo(fifo)
        snap = scan_directory(str(self.root))
        rows = {r["name"]: r for r in snap["rows"]}
        for item in (exe, jar, script, binary):
            self.assertTrue(rows[item.name]["canCompat"])
            self.assertFalse(rows[item.name]["canOpen"])
            self.assertEqual(snap["identities"][str(item)], file_identity(item.lstat()))
        for item in (text, link, fifo):
            self.assertFalse(rows[item.name]["canCompat"])
        self.assertTrue(rows[text.name]["canOpen"])

    def test_inspection_never_spawns_and_preserves_candidate_details(self):
        path = self.file("game.exe")
        before = file_identity(path.lstat())
        with patch("apps.compat.core.subprocess.run") as run:
            result = inspect_compat(str(path), before, lookup=lambda name: "/usr/bin/" + name if name == "wine" else None)
        run.assert_not_called()
        self.assertEqual(result["auto_engine"], "wine")
        self.assertEqual(result["inspection"]["format"], "mz-unclassified")
        candidates = {c["engine"]: c for c in result["candidates"]}
        self.assertTrue(candidates["wine"]["requires_prefix"])
        self.assertEqual(candidates["wine"]["status"], "command-found")
        self.assertEqual(candidates["mono"]["status"], "command-missing")

    def test_elf_library_readiness_is_explicit_and_rechecks_scanned_file(self):
        from apps.compat.tests.test_elf_libraries import fixture
        path = self.file("fixture.elf", fixture(kind=2))
        before = file_identity(path.lstat())
        with patch("apps.compat.elf_libraries.library_report") as read:
            inspect_compat(str(path), before, lookup=lambda _: None)
            read.assert_not_called()
            read.return_value = {"status": "observed"}
            self.assertEqual(elf_library_readiness(str(path), before)["status"], "observed")
            read.assert_called_once_with(str(path), sysroot=None)
            def changed(*args, **kwargs):
                path.write_bytes(b"changed")
                return {"status": "observed"}
            read.side_effect = changed
            with self.assertRaises(ValueError):
                elf_library_readiness(str(path), before)

    def test_apk_readiness_is_explicit_and_rechecks_scanned_file(self):
        import zipfile
        path = self.root / "fixture.apk"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("AndroidManifest.xml", "fixture")
        before = file_identity(path.lstat())
        with patch("apps.compat.package_readiness.readiness") as read:
            inspect_compat(str(path), before, lookup=lambda _: None)
            read.assert_not_called()
            read.return_value = {"engine": "apk", "status": "reported-running"}
            self.assertEqual(apk_readiness(str(path), before)["status"], "reported-running")
            read.assert_called_once()
            def changed(*args, **kwargs):
                path.write_bytes(b"changed")
                return {"engine": "apk", "status": "reported-running"}
            read.side_effect = changed
            with self.assertRaises(ValueError):
                apk_readiness(str(path), before)
            read.reset_mock(side_effect=True)
            with self.assertRaises(ValueError):
                apk_readiness(str(path), before)
            read.assert_not_called()

    def test_additional_file_routes_use_existing_approval_flow(self):
        engine = self.file("engine")
        engine.chmod(0o700)
        lookup = lambda _: str(engine)
        for name, adapter in (("flash.swf", "ruffle"), ("game.love", "love"),
                              ("tool.wasm", "wasmtime"), ("script.rb", "ruby")):
            with self.subTest(adapter=adapter):
                path = self.file(name)
                expected = file_identity(path.lstat())
                self.assertTrue(compat_candidate(str(path), path.stat().st_mode))
                with patch("apps.compat.core.subprocess.run") as run:
                    plan = prepare_compat(str(path), expected, adapter, lookup=lookup)
                    self.assertEqual(plan.operation, "launch")
                    self.assertEqual(plan.argv[-1], str(path))
                    run.assert_not_called()
                payload = approval_payload(str(path), expected, plan)
                with patch("apps.native.files_compat.execute", return_value=0) as run:
                    self.assertEqual(run_approved(payload, lookup=lookup), 0)
                    run.assert_called_once_with(plan)

    def test_recommendation_is_a_hint_and_does_not_approve(self):
        path = self.file("tool.wasm", b"\x00asm\x01\x00\x00\x00")
        expected = file_identity(path.lstat())
        with patch("apps.compat.core.subprocess.run") as run:
            result = inspect_compat(str(path), expected, lookup=lambda _: "/usr/bin/wasmtime")
        self.assertEqual(result["recommendation"]["engine"], "wasmtime")
        self.assertEqual(result["recommendation"]["basis"], "header-hint")
        self.assertEqual(result["preparation"]["engine"], "wasmtime")
        self.assertTrue(result["preparation"]["documentation"].startswith("https://"))
        self.assertEqual(result["install_plan"]["present"], ["wasmtime"])
        self.assertNotIn("plan", result)
        run.assert_not_called()

    def test_changed_links_and_non_candidates_rejected(self):
        path = self.file("game.exe")
        before = file_identity(path.lstat())
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            inspect_compat(str(path), before)
        link = self.root / "link.exe"
        link.symlink_to(path)
        with self.assertRaises(ValueError):
            inspect_compat(str(link), file_identity(link.lstat()))
        txt = self.file("normal.txt")
        with self.assertRaises(ValueError):
            inspect_compat(str(txt), file_identity(txt.lstat()))
        self.assertFalse(compat_candidate("relative.exe", path.stat().st_mode))

    def test_change_during_route_query_rejected(self):
        path = self.file("game.exe")
        expected = file_identity(path.lstat())
        def changed(*args, **kwargs):
            path.write_bytes(b"replacement")
            return {}
        with patch("apps.native.files_compat.routes", side_effect=changed):
            with self.assertRaises(ValueError):
                inspect_compat(str(path), expected)

    def test_plan_requires_candidate_and_keeps_install_distinct(self):
        engine = self.file("engine")
        engine.chmod(0o700)
        apk = self.file("app.apk")
        expected = file_identity(apk.lstat())
        with patch("apps.compat.core.subprocess.run") as run:
            plan = prepare_compat(str(apk), expected, "apk", None, lookup=lambda _: str(engine))
            self.assertEqual(plan.operation, "install")
            self.assertEqual(plan.argv, (str(engine), "app", "install", str(apk)))
            with self.assertRaises(ValueError):
                prepare_compat(str(apk), expected, "python", None, lookup=lambda _: str(engine))
            with self.assertRaises(ValueError):
                prepare_compat(str(apk), expected, "auto", None, lookup=lambda _: str(engine))
            run.assert_not_called()

    def test_approval_replans_and_compares_identity_before_execution(self):
        engine = self.file("engine")
        engine.chmod(0o700)
        app = self.file("app.jar")
        expected = file_identity(app.lstat())
        lookup = lambda _: str(engine)
        plan = prepare_compat(str(app), expected, "java", None, lookup=lookup)
        payload = approval_payload(str(app), expected, plan)
        with patch("apps.native.files_compat.execute", return_value=7) as run:
            self.assertEqual(run_approved(payload, lookup=lookup), 7)
            self.assertEqual(run.call_args.args[0], plan)
            run.reset_mock()
            engine.write_bytes(b"changed engine")
            with self.assertRaises(ValueError):
                run_approved(payload, lookup=lookup)
            run.assert_not_called()

    def test_approval_rejects_mutated_file_and_unapproved_arguments(self):
        engine = self.file("engine")
        engine.chmod(0o700)
        app = self.file("app.jar")
        expected = file_identity(app.lstat())
        lookup = lambda _: str(engine)
        plan = prepare_compat(str(app), expected, "java", None, lookup=lookup)
        payload = approval_payload(str(app), expected, plan)
        import json
        tampered = json.loads(payload)
        tampered["plan"]["argv"].append("--unexpected")
        with patch("apps.native.files_compat.execute") as run:
            with self.assertRaises(ValueError):
                run_approved(json.dumps(tampered), lookup=lookup)
            app.write_bytes(b"changed app")
            with self.assertRaises(ValueError):
                run_approved(payload, lookup=lookup)
            run.assert_not_called()

    def test_file_approval_rejects_injected_launch_profile(self):
        import json
        engine = self.file("engine")
        engine.chmod(0o700)
        target = self.file("tool.py")
        expected = file_identity(target.lstat())
        lookup = lambda _: str(engine)
        plan = prepare_compat(str(target), expected, "python", lookup=lookup)
        payload = approval_payload(str(target), expected, plan)
        with patch("apps.native.files_compat.execute", return_value=0) as run:
            self.assertEqual(run_approved(payload, lookup=lookup), 0)
            run.assert_called_once_with(plan)
            run.reset_mock()
            for key, value in (("arguments", ["--unexpected"]), ("cwd", str(self.root)), ("python_venv", str(self.root))):
                changed = json.loads(payload)
                changed["plan"][key] = value
                with self.assertRaises(ValueError):
                    run_approved(json.dumps(changed), lookup=lookup)
            run.assert_not_called()

    def test_sysroot_approval_rebuilds_exact_loader_and_root(self):
        import json
        from apps.compat.tests.test_elf_launch import elf
        engine = self.file("engine")
        engine.chmod(0o700)
        root = self.root / "guest"
        (root / "lib").mkdir(parents=True)
        loader = root / "lib/ld.so"
        loader.write_bytes(elf(183))
        target = self.file("arm.elf", elf(183, interpreter="/lib/ld.so"))
        expected = file_identity(target.lstat())
        lookup = lambda _: str(engine)
        plan = prepare_compat(str(target), expected, "qemu-aarch64", lookup=lookup, sysroot=str(root))
        payload = approval_payload(str(target), expected, plan)
        with patch("apps.native.files_compat.execute", return_value=0) as run:
            self.assertEqual(run_approved(payload, lookup=lookup), 0)
            run.assert_called_once_with(plan)
            run.reset_mock()
            tampered = json.loads(payload)
            tampered["plan"]["argv"][2] = "/"
            with self.assertRaises(ValueError):
                run_approved(json.dumps(tampered), lookup=lookup)
            loader.write_bytes(elf(62))
            with self.assertRaises(ValueError):
                run_approved(payload, lookup=lookup)
            run.assert_not_called()

    def test_bound_wine_without_path_and_approval_schema(self):
        import json
        from apps.compat.prefixes import PrefixManager
        root = self.root / "prefixes"
        binary_dir = self.root / "Wine" / "bin"
        binary_dir.mkdir(parents=True)
        for name in ("wine", "wineboot", "wineserver"):
            binary = binary_dir / name
            binary.write_bytes(b"test")
            binary.chmod(0o700)
        app = self.file("app.exe")
        expected = file_identity(app.lstat())
        manager = PrefixManager(root, lookup=lambda _: None)
        with patch("apps.compat.prefixes.root_path", return_value=root), patch(
                "apps.compat.prefixes.os.geteuid", return_value=1000):
            manager.create("work")
            manager.bind("work", str(binary_dir))
            prefix = root / "work"
            lookup = lambda _: None
            plan = prepare_compat(str(app), expected, "wine", str(prefix), lookup=lookup)
            self.assertEqual(plan.wine_engine_dir, str(binary_dir))
            self.assertEqual(plan.argv[0], str(binary_dir / "wine"))
            payload = approval_payload(str(app), expected, plan)
            with patch("apps.native.files_compat.execute", return_value=0) as execute:
                self.assertEqual(run_approved(payload, lookup=lookup), 0)
                execute.assert_called_once_with(plan)
                execute.reset_mock()
                tampered = json.loads(payload)
                tampered["plan"]["wine_engine_dir"] = None
                with self.assertRaises(ValueError):
                    run_approved(json.dumps(tampered), lookup=lookup)
                (binary_dir / "wineboot").write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    run_approved(payload, lookup=lookup)
                execute.assert_not_called()

    def test_wine_prefix_is_explicit_and_captured(self):
        engine = self.file("engine")
        engine.chmod(0o700)
        app = self.file("app.exe")
        expected = file_identity(app.lstat())
        prefix = self.root / "prefix"
        prefix.mkdir(mode=0o700)
        lookup = lambda _: str(engine)
        with self.assertRaises(ValueError):
            prepare_compat(str(app), expected, "wine", None, lookup=lookup)
        plan = prepare_compat(str(app), expected, "wine", str(prefix), lookup=lookup)
        self.assertEqual(dict(plan.environment)["WINEPREFIX"], str(prefix))
        self.assertTrue(any(directory and fp for _, directory, fp in plan.identities))


if __name__ == "__main__":
    unittest.main()
