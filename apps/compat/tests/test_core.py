# SPDX-License-Identifier: MIT
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import core
from apps.compat.__main__ import main


def lookup(name):
    return "/usr/bin/" + name


class CompatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.prefix = self.root / "prefix"
        self.prefix.mkdir(mode=0o700)

    def file(self, name, contents=b"test"):
        path = self.root / name
        path.write_bytes(contents)
        return path

    def plan(self, engine, target, prefix=None):
        return core.make_plan(engine, str(target), prefix, lookup=lookup)

    def test_probe_no_process_or_write(self):
        with patch("apps.compat.core.subprocess.run") as run:
            info = core.probe(lookup)
        run.assert_not_called()
        self.assertEqual(info["verification"], "presence-only")
        self.assertEqual(info["engines"]["wine"]["status"], "command-found")
        self.assertEqual(info["future"]["qemu"]["adapter"], "not-implemented")
        self.assertEqual(core.probe(lambda _: None)["engines"]["wine"]["status"], "command-missing")

    def test_wine_isolated_prefix_and_literal_path(self):
        path = self.file("한글 ; $(command).EXE")
        plan = self.plan("auto", path, str(self.prefix))
        self.assertEqual(plan.argv, ("/usr/bin/wine", str(path)))
        self.assertEqual(dict(plan.environment), {"WINEPREFIX": str(self.prefix)})
        self.assertEqual(plan.public()["verification"], "not-tested")

    def test_msi_and_apk_are_install_operations(self):
        msi = self.file("setup.msi")
        plan = self.plan("wine", msi, str(self.prefix))
        self.assertEqual(plan.operation, "install")
        self.assertEqual(plan.argv, ("/usr/bin/wine", "msiexec", "/i", str(msi)))
        apk = self.file("my app.apk")
        plan = self.plan("auto", apk)
        self.assertEqual(plan.operation, "install")
        self.assertEqual(plan.argv, ("/usr/bin/waydroid", "app", "install", str(apk)))

    def test_package_launchers(self):
        cases = [
            ("android", "com.example.app", ("/usr/bin/waydroid", "app", "launch", "com.example.app")),
            ("flatpak", "org.kde.krita", ("/usr/bin/flatpak", "run", "org.kde.krita")),
            ("snap", "example.app", ("/usr/bin/snap", "run", "example.app")),
            ("steam", "12345", ("/usr/bin/steam", "-applaunch", "12345")),
        ]
        for engine, target, argv in cases:
            with self.subTest(engine=engine):
                plan = self.plan(engine, target)
                self.assertEqual(plan.argv, argv)
                self.assertEqual(plan.operation, "launch")

    def test_id_rejections(self):
        for engine, target in [("android", "--help"), ("android", "a.b;foo"),
                               ("flatpak", "org.foo --command=sh"), ("snap", "-x"),
                               ("steam", "1;2"), ("steam", "4294967296"),
                               ("steam", "0"), ("auto", "org.kde.krita")]:
            with self.subTest(engine=engine, target=target), self.assertRaises(core.CompatError):
                self.plan(engine, target)

    def test_missing_or_relative_binary(self):
        for found in (None, "./flatpak"):
            with self.subTest(found=found), self.assertRaises(core.CompatError):
                core.make_plan("flatpak", "org.kde.krita", lookup=lambda _: found)

    def test_prefix_required_and_private(self):
        path = self.file("app.exe")
        with self.assertRaises(core.CompatError):
            self.plan("wine", path)
        with self.assertRaises(core.CompatError):
            self.plan("wine", path, str(self.root / "missing"))
        self.prefix.chmod(0o777)
        with self.assertRaises(core.CompatError):
            self.plan("wine", path, str(self.prefix))
        self.prefix.chmod(0o700)
        link = self.root / "link"
        link.symlink_to(self.prefix)
        with self.assertRaises(core.CompatError):
            self.plan("wine", path, str(link))
        with self.assertRaises(core.CompatError):
            self.plan("android", "com.example.app", str(self.prefix))

    def test_wrong_file_kind(self):
        for path in (self.root / "missing.exe", self.file("wrong.txt"), self.prefix):
            with self.subTest(path=path), self.assertRaises(core.CompatError):
                self.plan("wine", path, str(self.prefix))
        fifo = self.root / "fifo.exe"
        os.mkfifo(fifo)
        with self.assertRaises(core.CompatError):
            self.plan("wine", fifo, str(self.prefix))

    def test_appimage_validation_without_execution(self):
        path = self.file("app.AppImage", b"\x7fELF" + b"\0" * 4 + b"AI\x02\0")
        with self.assertRaises(core.CompatError):
            self.plan("appimage", path)
        path.chmod(0o700)
        self.assertEqual(self.plan("auto", path).argv, (str(path),))
        invalid = self.file("bad.AppImage")
        invalid.chmod(0o700)
        with self.assertRaises(core.CompatError):
            self.plan("appimage", invalid)

    def appimage(self):
        path = self.file("app.AppImage", b"\x7fELF" + b"\0" * 4 + b"AI\x02\0")
        path.chmod(0o700)
        return path

    def replace_appimage(self, path):
        path.rename(self.root / "saved.AppImage")
        path.write_bytes(b"not an AppImage")
        path.chmod(0o700)

    def test_appimage_replaced_at_executable_permission_check(self):
        path = self.appimage()
        access = os.access

        def replace_at_access(value, mode):
            if mode == os.X_OK:
                self.replace_appimage(path)
            return access(value, mode)

        with patch.object(os, "access", side_effect=replace_at_access):
            with self.assertRaises(core.CompatError):
                self.plan("appimage", path)
        self.assertEqual(path.read_bytes(), b"not an AppImage")

    def test_appimage_replaced_after_header_check_before_plan(self):
        path = self.appimage()
        check = core.checked_appimage

        def replace_after_check(value):
            result = check(value)
            self.replace_appimage(path)
            return result

        with patch.object(core, "checked_appimage", side_effect=replace_after_check):
            with self.assertRaises(core.CompatError):
                self.plan("appimage", path)

    def test_appimage_in_place_edit_during_permission_check(self):
        path = self.appimage()
        access = os.access

        def edit_at_access(value, mode):
            if mode == os.X_OK:
                path.write_bytes(b"not an AppImage")
            return access(value, mode)

        with patch.object(os, "access", side_effect=edit_at_access):
            with self.assertRaises(core.CompatError):
                self.plan("appimage", path)

    def test_appimage_plan_retains_checked_identity(self):
        path = self.appimage()
        plan = self.plan("appimage", path)
        self.assertEqual(plan.identities, ((str(path), False, core.optional_fingerprint(path)),))
        core.validate_plan_identity(plan)
        self.replace_appimage(path)
        with self.assertRaises(core.CompatError):
            core.validate_plan_identity(plan)

    def test_appimage_fifo_rejected_before_read_open(self):
        path = self.root / "app.AppImage"
        os.mkfifo(path)
        real_open = os.open
        read_opens = []

        def record(value, flags, *args, **kwargs):
            if not flags & os.O_PATH:
                read_opens.append(value)
            return real_open(value, flags, *args, **kwargs)

        with patch.object(os, "open", side_effect=record):
            with self.assertRaises(core.CompatError):
                core.checked_appimage(path)
        self.assertEqual(read_opens, [])

    def test_execute_no_shell_or_root(self):
        binary = self.file("wine-engine")
        binary.chmod(0o700)
        plan = core.make_plan("wine", str(self.file("file ; name.exe")), str(self.prefix), lookup=lambda _: str(binary))
        with patch("apps.compat.core.os.geteuid", return_value=1000), \
                patch("apps.compat.core.subprocess.run") as run:
            run.return_value.returncode = 7
            self.assertEqual(core.execute(plan), 7)
            args, kwargs = run.call_args
            self.assertEqual(args[0], plan.argv)
            self.assertFalse(kwargs["shell"])
            self.assertEqual(kwargs["env"]["WINEPREFIX"], str(self.prefix))
        with patch("apps.compat.core.os.geteuid", return_value=0), \
                patch("apps.compat.core.subprocess.run") as run:
            with self.assertRaises(core.CompatError):
                core.execute(plan)
            run.assert_not_called()

    def test_cli_plan_never_executes(self):
        output = io.StringIO()
        with patch("apps.compat.__main__.make_plan", return_value=self.plan("steam", "123")), \
                patch("apps.compat.__main__.execute") as run, contextlib.redirect_stdout(output):
            self.assertEqual(main(["plan", "steam", "123"]), 0)
        run.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())["operation"], "launch")

    def test_cli_profile_preview_and_bad_json(self):
        path = self.file("tool.py")
        profile = {"args": ["--flag", "space value", ""], "cwd": str(self.root), "venv": None}
        output = io.StringIO()
        with patch("apps.compat.__main__.execute") as run, contextlib.redirect_stdout(output):
            self.assertEqual(main(["plan", "python", str(path), "--profile-json", json.dumps(profile)]), 0)
            self.assertEqual(json.loads(output.getvalue())["argv"][-3:], profile["args"])
            self.assertEqual(json.loads(output.getvalue())["cwd"], str(self.root))
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["run", "python", str(path), "--profile-json", "null"]), 2)
            run.assert_not_called()

    def test_cli_library_candidates_are_read_only(self):
        output = io.StringIO()
        with patch("apps.compat.elf_libraries.library_report", return_value={"status": "observed"}) as read, \
                patch("apps.compat.__main__.execute") as run, contextlib.redirect_stdout(output):
            self.assertEqual(main(["runtime", "check-libraries", "/tmp/app", "--sysroot", "/tmp/guest",
                                   "--directory", "/opt/lib", "--directory", "/usr/local/lib"]), 0)
            read.assert_called_once_with("/tmp/app", sysroot="/tmp/guest", directories=["/opt/lib", "/usr/local/lib"])
            self.assertEqual(json.loads(output.getvalue())["status"], "observed")
            run.assert_not_called()

    def test_cli_package_readiness_is_read_only(self):
        output = io.StringIO()
        with patch("apps.compat.package_readiness.readiness", return_value={"status": "unknown"}) as read, \
                patch("apps.compat.__main__.execute") as run, contextlib.redirect_stdout(output):
            self.assertEqual(main(["runtime", "readiness", "android", "com.example.app"]), 0)
            read.assert_called_once_with("android", "com.example.app")
            self.assertEqual(json.loads(output.getvalue())["status"], "unknown")
            run.assert_not_called()

    def test_cli_scoped_inventory_is_explicit(self):
        with patch("apps.compat.scoped_inventory.discover_scopes", return_value={"status": "snapshot"}) as read, \
                patch("apps.compat.__main__.execute") as run, contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["inventory", "bottles-flatpak", "--environment", "Work"]), 0)
            read.assert_called_once_with("bottles-flatpak", "Work")
            self.assertEqual(json.loads(output.getvalue())["status"], "snapshot")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["inventory", "flatpak", "--environment", "Work"]), 2)
            run.assert_not_called()

    def test_cli_explicit_run_and_failure(self):
        with patch("apps.compat.__main__.make_plan", return_value=self.plan("steam", "123")), \
                patch("apps.compat.__main__.execute", return_value=9) as run:
            self.assertEqual(main(["run", "steam", "123"]), 9)
        run.assert_called_once()
        with patch("apps.compat.__main__.make_plan", side_effect=core.CompatError("missing")), \
                patch("apps.compat.__main__.execute") as run, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["run", "steam", "123"]), 2)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
