#!/usr/bin/env python3
"""Stage the actual standalone payload; smoke the installed QML with real Qt."""
import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
import venv
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import touch_session as session
from apps.native.native_package import bundle_lock


class InstalledNativeTests(unittest.TestCase):
    def test_update_does_not_replace_working_desktop_launchers_with_a_python_without_qt(self):
        import PySide6

        with tempfile.TemporaryDirectory(prefix="mallow apps 한글 ") as tmp:
            home = Path(tmp)
            tools = home / "release"
            tools.mkdir()
            for name in ("marshmallow-compositor", "marshmallow-daemon"):
                tool = tools / name
                tool.write_text("#!/bin/sh\nexit 0\n")
                tool.chmod(0o755)
            runtime = home / "run"
            runtime.mkdir(mode=0o700)
            # Visible during installation, but deliberately ignored by the
            # desktop command's -E -s. The empty venv never installs packages.
            bare = home / "다른 환경"
            venv.EnvBuilder(with_pip=False, symlinks=True).create(bare)
            python = bare / "bin/python3"
            env = dict(os.environ, HOME=tmp, XDG_DATA_HOME=str(home / "data"),
                       XDG_CONFIG_HOME=str(home / "config"), XDG_RUNTIME_DIR=str(runtime),
                       XDG_CACHE_HOME=str(home / "cache"), QT_QPA_PLATFORM="offscreen",
                       QT_QUICK_BACKEND="software", PYTHONPATH=str(Path(PySide6.__file__).parents[1]))
            menu = home / "data/applications"

            def manage(interpreter, action):
                result = subprocess.run([interpreter, "-B", "-c",
                    "import laptop,sys; laptop.check_app_modules(); "
                    "laptop.manage(sys.argv[1],sys.argv[2]); laptop.report_apps()", action, tools],
                    env=env, cwd=ROOT, capture_output=True, text=True, timeout=45)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result.stdout

            def launch():
                desktop = (menu / "org.marshmallow.calendar.desktop").read_text()
                fields = dict(line.split("=", 1) for line in desktop.splitlines() if "=" in line)
                argv = shlex.split(fields["Exec"])
                self.assertEqual(argv[1:], ["-E", "-s", "-B", "-m", "apps.native", "calendar"])
                return subprocess.run([*argv, "--check-runtime"], cwd=fields["Path"].replace(r"\s", " "),
                                      env=env, capture_output=True, text=True, timeout=15)

            report = manage(python, "install")
            failed = launch()
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("PySide6", failed.stderr)
            with self.subTest(stage="dependency reports use desktop isolation"):
                self.assertIn("[선택 누락] PySide6 · 내장 앱 공통", report)
                self.assertIn("[앱 의존성 누락] PySide6 · 내장 앱 공통", report)
                self.assertIn("laptop.py update", report)

            # Updating under the working Qt environment repairs broken launchers.
            manage(sys.executable, "update")
            repaired = launch()
            self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
            self.assertIn("runtime check: ok", repaired.stdout)
            entries = {entry: entry.read_bytes() for entry in menu.glob("*.desktop")}
            self.assertIn(menu / "org.marshmallow.calculator.desktop", entries)
            self.assertIn(menu / "org.marshmallow.files.desktop", entries)

            installed_icons = """
import sys
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication, QImage
from apps.native import host
from apps.native.__main__ import main

app_id, png = sys.argv[1:]
create = host.create_engine

def verify_icon(name, model):
    assert name == app_id
    icon = QGuiApplication.windowIcon()
    assert not icon.isNull(), name
    artwork = QImage(png)
    assert artwork.width() == artwork.height() == 96, name
    # Un-premultiplying rounds differently per CPU; compare premultiplied pixels.
    rendered = icon.pixmap(96, 96).toImage()
    assert artwork.convertToFormat(rendered.format()) == rendered, name
    for size in (16, 24, 48):
        image = icon.pixmap(size, size).toImage()
        assert image.width() == image.height() == size, (name, size)
        assert image.pixelColor(0, 0).alpha() == 0, (name, size)
        assert image.pixelColor(size // 2, size // 2).alpha() == 255, (name, size)
    QTimer.singleShot(100, QGuiApplication.quit)
    return create(name, model)

host.create_engine = verify_icon
raise SystemExit(main([app_id]))
"""
            for app_id in ("files", "notes", "photos"):
                with self.subTest(icon=app_id):
                    name = f"org.marshmallow.{app_id}"
                    desktop = menu / (name + ".desktop")
                    self.assertIn(f"\nIcon={name}\n", desktop.read_text())
                    png = home / f"data/icons/hicolor/96x96/apps/{name}.png"
                    result = subprocess.run(
                        [sys.executable, "-E", "-s", "-B", "-c", installed_icons, app_id, png],
                        cwd=home / ".local/share/marshmallow-laptop" / session.STANDALONE_PRODUCT / session.VERSION,
                        env=env, capture_output=True, text=True, timeout=15)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            # Force a real payload and receipt update, not a no-op.
            (tools / "marshmallow-daemon").write_text("#!/bin/sh\n# changed\nexit 0\n")
            report = manage(python, "update")
            self.assertIn("기존 앱 메뉴 항목을 유지", report)
            kept = launch()
            self.assertEqual(kept.returncode, 0, kept.stdout + kept.stderr)
            self.assertEqual({entry: entry.read_bytes() for entry in menu.glob("*.desktop")}, entries)
            # Preserved entries are still owned by the updated receipt.
            subprocess.run([python, "-B", "-c", "import laptop; laptop.manage('remove')"],
                           env=env, cwd=ROOT, capture_output=True, check=True, timeout=45)
            self.assertFalse(list(menu.glob("*.desktop")))

    def test_installed_runtime_without_checkout(self):
        with tempfile.TemporaryDirectory(prefix="mallow-native-smoke-") as tmp:
            root = Path(tmp)
            layout = session.Layout(root / "data", root / "config", standalone=True)
            daemon = root / "daemon-fixture"
            daemon.write_text("#!/bin/sh\nexit 0\n")
            daemon.chmod(0o755)
            # No compositor or Rust daemon launch is needed to validate Qt.
            with patch.object(session, "standalone_daemon", return_value=daemon):
                payloads = session.sources(layout, {"task-manager"})
            layout.bundle.parent.mkdir(parents=True)
            session.copy_payload(payloads["bundle"], layout.bundle)
            self.assertTrue((layout.bundle / "apps/native/qml/Processes.qml").is_file())
            for relative in ("board_core.py", "board_host.py", "qml/ReferenceBoard.qml", "qml/ReferenceCard.qml"):
                self.assertTrue((layout.bundle / "apps/native" / relative).is_file(), relative)
            for relative in ("archive_catalog.py", "archive_fs.py", "archive_host.py", "archive_zip.py",
                             "qml/ArchiveManager.qml"):
                self.assertTrue((layout.bundle / "apps/native" / relative).is_file(), relative)
            for relative in ("clipboard_history.py", "clipboard_host.py", "qml/ClipboardManager.qml",
                             "disk_host.py", "disk_scan.py", "qml/DiskAnalyzer.qml", "qml/DiskBreakdown.qml"):
                self.assertTrue((layout.bundle / "apps/native" / relative).is_file(), relative)
            for relative in ("photos.py", "photos_host.py", "photo_history.py", "qml/Photos.qml",
                             "qml/PhotosTools.qml", "pdf_core.py", "pdf_host.py", "qml/Pdf.qml",
                             "qml/PdfTools.qml",
                             "font_catalog.py", "fonts_host.py", "qml/Fonts.qml", "qml/FontPreview.qml"):
                self.assertTrue((layout.bundle / "apps/native" / relative).is_file(), relative)
            self.assertFalse((layout.bundle / "apps/native/tests").exists())
            self.assertTrue((layout.bundle / "apps/compat/core.py").is_file())
            for component in ("FilesCompatDialog", "FilesPreviewDialog", "FilesSplitPane"):
                self.assertTrue((layout.bundle / "apps/native/qml" / (component + ".qml")).is_file(), component)
            self.assertTrue((layout.bundle / "apps/native/qml/CompatCenter.qml").is_file())
            self.assertTrue((layout.bundle / "apps/native/compat_center.py").is_file())
            self.assertTrue((layout.bundle / "apps/native/compat_launcher.py").is_file())
            self.assertTrue((layout.bundle / "apps/native/compat_wine.py").is_file())
            self.assertTrue((layout.bundle / "apps/compat/setup.py").is_file())
            self.assertTrue((layout.bundle / "apps/native/qml/CompatSetupDialog.qml").is_file())
            self.assertTrue((layout.bundle / "apps/compat/vm.py").is_file())
            self.assertTrue((layout.bundle / "apps/compat/vm_profiles.py").is_file())
            self.assertTrue((layout.bundle / "apps/compat/firmware.py").is_file())
            self.assertTrue((layout.bundle / "apps/compat/tpm.py").is_file())
            self.assertTrue((layout.bundle / "apps/compat/qmp.py").is_file())
            self.assertTrue((layout.bundle / "apps/compat/qcow.py").is_file())
            self.assertTrue((layout.bundle / "apps/compat/vm_backup.py").is_file())
            self.assertTrue((layout.bundle / "apps/native/qml/CompatVMControlDialog.qml").is_file())
            self.assertTrue((layout.bundle / "apps/native/qml/CompatVMDialog.qml").is_file())
            self.assertTrue((layout.bundle / "apps/native/qml/CompatDiscoveryDialog.qml").is_file())
            self.assertFalse((layout.bundle / "apps/compat/tests").exists())
            self.assertIn(str(layout.bundle).encode(), payloads["task-manager"])
            before = session.recorded(session.signature(layout.bundle))
            runtime = root / "runtime"
            runtime.mkdir(mode=0o700)
            env = {**os.environ, "HOME": str(root), "XDG_DATA_HOME": str(layout.data),
                   "XDG_CONFIG_HOME": str(layout.config), "XDG_RUNTIME_DIR": str(runtime),
                   "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"}
            # Use the CI Qt interpreter, not assume system PySide6 is installed.
            argv = [sys.executable, "-E", "-s", "-B", "-m", "apps.native", "processes", "--check-runtime"]
            diagnosis = [*argv[:5], "apps.native.diagnostic", "calculator", "--timeout", "5", "--json"]
            with bundle_lock(layout.base, exclusive=True):
                denied = subprocess.run(argv, cwd=layout.bundle, env=env,
                                        capture_output=True, text=True, timeout=30)
                self.assertNotEqual(denied.returncode, 0)
                self.assertIn("설치 변경 중", denied.stderr)
                locked = subprocess.run(diagnosis, cwd=layout.bundle, env=env,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(locked.returncode, 1, locked.stderr)
                locked_row, = json.loads(locked.stdout)["results"]
                self.assertEqual(locked_row["status"], "failed")
                self.assertIn("설치 변경 중", locked_row["output"])
            checked = subprocess.run(diagnosis, cwd=layout.bundle, env=env,
                                     capture_output=True, text=True, timeout=10)
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            report = json.loads(checked.stdout)
            row, = report["results"]
            self.assertEqual((report["version"], report["mode"]), (1, "offscreen"))
            self.assertEqual((row["app"], row["status"], row["returncode"]), ("calculator", "ok", 0))
            self.assertIn("runtime check: ok", row["output"])
            legacy_calculator = subprocess.run([*argv[:-2], "calculator", "--check-runtime"],
                                               cwd=layout.bundle, env=env, capture_output=True,
                                               text=True, timeout=10)
            self.assertEqual(legacy_calculator.returncode, 2, legacy_calculator.stdout)
            self.assertIn("--check-runtime", legacy_calculator.stderr)
            result = subprocess.run(argv, cwd=layout.bundle, env=env,
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("runtime check: ok", result.stdout)
            archive = subprocess.run([*argv[:-2], "archive", "--check-runtime"],
                                     cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(archive.returncode, 0, archive.stdout + archive.stderr)
            self.assertIn("runtime check: ok", archive.stdout)
            disk = subprocess.run([*argv[:-2], "disk", "--check-runtime"],
                                  cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(disk.returncode, 0, disk.stdout + disk.stderr)
            self.assertIn("runtime check: ok", disk.stdout)
            files_runtime = """
from pathlib import Path
import shlex
import sys
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtTest import QTest
from apps.native.host import create_engine, dispose_native_host, make_host

def settle(predicate):
    for _ in range(150):
        if predicate():
            return
        QTest.qWait(20)
    assert predicate(), "Files worker did not settle"

app = QGuiApplication([])
home = Path(sys.argv[1])
image_path = home / "installed.png"
image = QImage(60, 40, QImage.Format.Format_RGBA8888)
image.fill(0xff006688)
assert image.save(str(image_path))
host = make_host("files", files_home=home, reduced_motion=True)
engine, url = create_engine("files", host)
warnings = []
engine.warnings.connect(lambda errors: warnings.extend(error.toString() for error in errors))
try:
    engine.load(url)
    assert engine.rootObjects(), warnings
    settle(lambda: not host.busy and host.currentPath == str(home))
    assert host.openSplit(str(home))
    settle(lambda: not host.busy and host.splitPath == str(home))
    assert host.requestPreview(str(image_path))
    settle(lambda: not host.previewBusy)
    assert host.preview.get("imageInfo", {}).get("previewWidth") == 60, host.preview
    assert not warnings, warnings
finally:
    dispose_native_host(host, engine)
"""
            files_home = root / "files-home"
            files_home.mkdir()
            files = subprocess.run([sys.executable, "-E", "-s", "-B", "-c", files_runtime, str(files_home)],
                                   cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(files.returncode, 0, files.stdout + files.stderr)
            for app_name, data_file in (("calendar", "calendar/events.sqlite3"),
                                        ("tasks", "tasks/tasks.sqlite3"),
                                        ("reader", "reader/feeds.sqlite3"),
                                        ("fonts", "fonts/favorites.sqlite3")):
                check = subprocess.run([*argv[:-2], app_name, "--check-runtime"],
                                       cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                self.assertIn("runtime check: ok", check.stdout)
                self.assertFalse((layout.data / "marshmallow" / data_file).exists())
            clipboard = subprocess.run([*argv[:-2], "clipboard", "--check-runtime"],
                                       cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(clipboard.returncode, 0, clipboard.stdout + clipboard.stderr)
            self.assertIn("runtime check: ok", clipboard.stdout)
            self.assertFalse((layout.data / "marshmallow/clipboard").exists())
            for app_name in ("video", "music"):
                modules = ("PySide6.QtMultimedia",)
                if app_name == "music":
                    modules += ("mutagen", "PIL")
                available = all(importlib.util.find_spec(module) is not None for module in modules)
                with self.subTest(app=app_name, multimedia_available=available):
                    check = subprocess.run([*argv[:-2], app_name, "--check-runtime"],
                                           cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
                    self.assertEqual(check.returncode, 0 if available else 1, check.stdout + check.stderr)
                    if available:
                        self.assertIn("runtime check: ok", check.stdout)
                    else:
                        self.assertIn(app_name + ":", check.stderr)
                        self.assertIn("PySide6-Addons", check.stderr)
                        self.assertNotIn("Traceback", check.stderr)
            self.assertFalse((layout.data / "marshmallow/music/library.sqlite3").exists())
            pillow_available = importlib.util.find_spec("PIL") is not None
            reference = subprocess.run([*argv[:-2], "reference", "--check-runtime"],
                                       cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(reference.returncode, 0 if pillow_available else 1,
                             reference.stdout + reference.stderr)
            if pillow_available:
                self.assertIn("runtime check: ok", reference.stdout)
            else:
                self.assertIn("reference: PIL.Image 필요", reference.stderr)
                self.assertIn("Pillow==12.3.0", reference.stderr)
                self.assertNotIn("Traceback", reference.stderr)
            self.assertFalse((layout.data / "marshmallow/reference").exists())
            from PySide6.QtGui import QImage
            photo = root / "- 사진 100%.png"
            image = QImage(80, 40, QImage.Format.Format_RGB32)
            image.fill(0xff123456)
            self.assertTrue(image.save(str(photo)))
            original = photo.read_bytes()
            for args in ([], ["--", str(photo)]):
                with self.subTest(photo_arguments=args):
                    check = subprocess.run([*argv[:-2], "photos", "--check-runtime", *args],
                                           cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
                    self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                    self.assertIn("runtime check: ok", check.stdout)
            # Expand the opt-in desktop entry's local-file code as one argument.
            registration = subprocess.run(
                [sys.executable, "-E", "-s", "-B", "-m", "apps.native.launcher", "register", "photos"],
                cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(registration.returncode, 0, registration.stdout + registration.stderr)
            entry = layout.data / "applications/org.marshmallow.photos.desktop"
            exec_line = next(line[5:] for line in entry.read_text().splitlines() if line.startswith("Exec="))
            tokens = shlex.split(exec_line)
            self.assertEqual(tokens[4:], ["-m", "apps.native", "photos", "--", "%f"])
            launch = [str(photo) if token == "%f" else token for token in tokens]
            probe = """
from pathlib import Path
import sys
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from apps.native import host as runtime
from apps.native.__main__ import main

filename = Path(sys.argv[-1]).name
create = runtime.create_engine
warnings = []

def observe(app_name, host):
    engine, url = create(app_name, host)
    engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))

    def verify_open_and_edit():
        if host.busy:
            QTimer.singleShot(20, verify_open_and_edit)
            return

        def find(window, matches):
            pending = [window.contentItem()]
            while pending:
                child = pending.pop()
                if child.isVisible() and matches(child):
                    return child
                pending.extend(child.childItems())
            return None

        def click(item, window):
            assert item is not None
            center = item.mapToScene(item.boundingRect().center())
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             QPoint(round(center.x()), round(center.y())))
            QTest.qWait(30)

        try:
            assert host.ready and host.filename == filename, (host.filename, host.status)
            window = engine.rootObjects()[0]
            preview = find(window, lambda item: item.objectName() == "photoCanvasImage")
            assert preview is not None
            if preview.property("paintedWidth") <= 0:
                QTimer.singleShot(20, verify_open_and_edit)
                return
            edit_button = find(window, lambda item: item.property("text") == "편집"
                               and item.property("checkable") is True)
            click(edit_button, window)
            click(find(window, lambda item: item.objectName() == "photoRotate"), window)
            assert host.dirty and host.canUndo and not warnings, warnings
            print("desktop file opened in the Photos editor")
            QGuiApplication.exit(0)
        except Exception:
            import traceback
            traceback.print_exc()
            QGuiApplication.exit(1)

    QTimer.singleShot(20, verify_open_and_edit)
    return engine, url

runtime.create_engine = observe
raise SystemExit(main(sys.argv[1:]))
"""
            opened = subprocess.run([*launch[:4], "-c", probe, *launch[6:]], cwd=layout.bundle,
                                    env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(opened.returncode, 0, opened.stdout + opened.stderr)
            self.assertIn("desktop file opened in the Photos editor", opened.stdout)
            photos_launcher = [sys.executable, "-E", "-s", "-B", "-m", "apps.native.photos_launcher"]
            entry_bytes = entry.read_bytes()
            for action, registered in (("status", True), ("remove", False), ("status", False),
                                       ("register", True), ("remove", False)):
                with self.subTest(photos_launcher_action=action):
                    check = subprocess.run([*photos_launcher, action], cwd=layout.bundle,
                                           env=env, capture_output=True, text=True, timeout=30)
                    self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                    self.assertEqual(entry.is_file(), registered)
                    if registered:
                        self.assertEqual(entry.read_bytes(), entry_bytes)
            missing_photo = subprocess.run([*argv[:-2], "photos", "--check-runtime", "--", str(root / "missing.png")],
                                           cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(missing_photo.returncode, 1, missing_photo.stdout + missing_photo.stderr)
            self.assertNotIn("runtime check: ok", missing_photo.stdout)
            self.assertNotIn("Traceback", missing_photo.stderr)
            self.assertEqual(photo.read_bytes(), original)
            pdfium_available = importlib.util.find_spec("pypdfium2") is not None
            pdf = subprocess.run([*argv[:-2], "pdf", "--check-runtime"],
                                 cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(pdf.returncode, 0 if pdfium_available and pillow_available else 1,
                             pdf.stdout + pdf.stderr)
            if pdfium_available and pillow_available:
                self.assertIn("runtime check: ok", pdf.stdout)
            else:
                self.assertIn("pdf:", pdf.stderr)
                self.assertIn("pypdfium2==5.8.0" if not pdfium_available else "Pillow==12.3.0", pdf.stderr)
                self.assertNotIn("Traceback", pdf.stderr)
            self.assertEqual(session.recorded(session.signature(layout.bundle)), before)


if __name__ == "__main__":
    unittest.main()
