"""Files desktop arguments and the first directory visible in Files.qml."""
from contextlib import redirect_stderr
import importlib.util
from io import StringIO
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from apps.native import __main__ as launch
from apps.native.diagnostic import isolated_environment


ROOT = Path(__file__).resolve().parents[3]


class FilesLaunchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "한 글 # % $ (1)"
        self.folder.mkdir()
        (self.folder / "visible.txt").touch()

    def test_only_files_accepts_a_folder_and_keeps_photo_open_separate(self):
        with patch.object(launch, "_run", return_value=0) as run:
            for args in (["files", "--", str(self.folder)], ["--dark", "files", str(self.folder) + "/"]):
                with self.subTest(args=args):
                    self.assertEqual(launch.main(args), 0)
                    self.assertIsNone(run.call_args.args[0].photo_path)
                    self.assertEqual(run.call_args.kwargs, {"files_start": str(self.folder)})
            self.assertEqual(launch.main(["files", "--"]), 0)
            self.assertEqual(run.call_args.kwargs, {})

    def test_unsafe_or_non_directory_targets_cannot_start_an_app(self):
        unsafe = self.root / "bad\nname"
        unsafe.mkdir()
        link = self.root / "alias"
        link.symlink_to(unsafe)
        bidi = self.root / "bad\u202ename"
        bidi.mkdir()
        invalid = ["", ".", "--dark", str(self.folder / "visible.txt"), str(self.root / "missing"),
                   self.folder.as_uri(), "smb://host/share", "/" + str(self.folder),
                   str(self.folder / ".."), str(unsafe), str(bidi), str(link), "/bad\0name", "/\udcff"]
        cases = [["files", "--", path] for path in invalid]
        cases += [["notes", "--", str(self.folder)], ["files", str(self.folder), str(self.root)]]
        for args in cases:
            with self.subTest(args=args), redirect_stderr(StringIO()), patch.object(launch, "_run") as run:
                with self.assertRaises(SystemExit) as error:
                    launch.main(args)
                self.assertEqual(error.exception.code, 2)
                run.assert_not_called()

    @unittest.skipUnless(shutil.which("gio"), "requires GIO")
    def test_shell_home_opens_with_existing_gio_handler_without_changing_defaults(self):
        env = isolated_environment(self.root)
        tools = Path(env["PATH"])
        tools.mkdir()
        (tools / "gio").symlink_to(shutil.which("gio"))
        handler = tools / "folders"
        handler.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$HOME/received"\n')
        handler.chmod(0o700)
        apps = Path(env["XDG_DATA_HOME"]) / "applications"
        apps.mkdir()
        (apps / "folders.desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName=Folders\nExec={handler} %f\nMimeType=inode/directory;\n")
        defaults = Path(env["XDG_CONFIG_HOME"]) / "mimeapps.list"
        content = "[Default Applications]\ninode/directory=folders.desktop;\n"
        defaults.write_text(content)
        result = subprocess.run([sys.executable, "-S", "-B", "-m", "apps.native.files_launch"],
                                cwd=ROOT, env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        received = Path(env["HOME"]) / "received"
        deadline = time.monotonic() + 3
        while not received.exists() and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(received.read_text().splitlines(), [env["HOME"]])
        self.assertEqual(defaults.read_text(), content)

    @unittest.skipUnless(importlib.util.find_spec("PySide6"), "requires PySide6")
    def test_window_shows_requested_directory_then_home_uses_real_home(self):
        env = isolated_environment(self.root)
        self.check_window(env, "files", "--", str(self.folder))

    @unittest.skipUnless(importlib.util.find_spec("PySide6"), "requires PySide6")
    def test_shell_home_without_a_handler_shows_the_files_window(self):
        env = isolated_environment(self.root)
        (Path(env["HOME"]) / "visible.txt").touch()
        if shutil.which("gio"):
            tools = Path(env["PATH"])
            tools.mkdir()
            (tools / "gio").symlink_to(shutil.which("gio"))
        self.check_window(env)

    def check_window(self, env, *args):
        probe = """
import sys
from pathlib import Path
from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QGuiApplication
from apps.native import host as runtime
if len(sys.argv) > 1:
    from apps.native.__main__ import main
else:
    from apps.native.files_launch import main

create = runtime.create_engine
def observe(name, host):
    engine, url = create(name, host)
    errors = []
    engine.warnings.connect(lambda warnings: errors.extend(e.toString() for e in warnings))
    def check(first=True):
        if host.busy:
            QTimer.singleShot(10, lambda: check(first))
            return
        try:
            window = engine.rootObjects()[0]
            path = window.findChild(QObject, "filesPath")
            assert window.isVisible() and path.isVisible()
            expected = sys.argv[-1] if first and len(sys.argv) > 1 else str(Path.home())
            assert host.homePath == str(Path.home())
            assert path.property("text") == host.currentPath == expected, (host.currentPath, host.error)
            assert not errors, errors
            if first:
                assert [row["name"] for row in host.rows] == ["visible.txt"] and not host.canBack
                host.goHome()
                QTimer.singleShot(10, lambda: check(False))
                return
            print("folder and home displayed")
            QGuiApplication.exit(0)
        except Exception:
            import traceback
            traceback.print_exc()
            QGuiApplication.exit(1)
    QTimer.singleShot(10, check)
    return engine, url
runtime.create_engine = observe
raise SystemExit(main())
"""
        result = subprocess.run([sys.executable, "-E", "-s", "-B", "-c", probe, *args],
                                cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("folder and home displayed", result.stdout)
