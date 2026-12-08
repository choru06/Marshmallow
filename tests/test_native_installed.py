#!/usr/bin/env python3
"""Stage the actual standalone payload; smoke the installed QML with real Qt."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import touch_session as session
from apps.native.native_package import bundle_lock


class InstalledNativeTests(unittest.TestCase):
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
                             "qml/PdfTools.qml"):
                self.assertTrue((layout.bundle / "apps/native" / relative).is_file(), relative)
            self.assertFalse((layout.bundle / "apps/native/tests").exists())
            self.assertTrue((layout.bundle / "apps/compat/core.py").is_file())
            self.assertTrue((layout.bundle / "apps/native/qml/FilesCompatDialog.qml").is_file())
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
            with bundle_lock(layout.base, exclusive=True):
                denied = subprocess.run(argv, cwd=layout.bundle, env=env,
                                        capture_output=True, text=True, timeout=30)
                self.assertNotEqual(denied.returncode, 0)
                self.assertIn("설치 변경 중", denied.stderr)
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
            for app_name, data_file in (("calendar", "calendar/events.sqlite3"),
                                        ("tasks", "tasks/tasks.sqlite3"),
                                        ("reader", "reader/feeds.sqlite3")):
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
            photo = root / "photo with spaces.png"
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
