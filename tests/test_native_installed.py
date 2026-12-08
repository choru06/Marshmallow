#!/usr/bin/env python3
"""Stage the actual standalone payload; smoke the installed QML with real Qt."""
import os
import json
import importlib.util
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
            self.assertTrue((layout.bundle / "apps/native/qml/Photos.qml").is_file())
            self.assertTrue((layout.bundle / "apps/native/qml/Pdf.qml").is_file())
            self.assertFalse((layout.bundle / "apps/native/tests").exists())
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
            for app_name, data_file in (("calendar", "calendar/events.sqlite3"),
                                        ("tasks", "tasks/tasks.sqlite3")):
                check = subprocess.run([*argv[:-2], app_name, "--check-runtime"],
                                       cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                self.assertIn("runtime check: ok", check.stdout)
                self.assertFalse((layout.data / "marshmallow" / data_file).exists())
            for app_name in ("calculator", "gallery", "notes", "files", "fonts", "disk", "clipboard", "reader", "archive"):
                check = subprocess.run([*argv[:-2], app_name, "--check-runtime"],
                                       cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                self.assertIn("runtime check: ok", check.stdout)
            for data_file in ("fonts/favorites.sqlite3", "reader/feeds.sqlite3"):
                self.assertFalse((layout.data / "marshmallow" / data_file).exists())
            diagnostic = subprocess.run([*argv[:-2][:-1], "apps.native.launcher", "doctor",
                                         "calculator", "--run", "--json", "--timeout", "20"],
                                        cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(diagnostic.returncode, 0, diagnostic.stdout + diagnostic.stderr)
            report = json.loads(diagnostic.stdout)
            self.assertEqual((report["mode"], report["results"][0]["app"], report["results"][0]["status"]),
                             ("offscreen", "calculator", "ok"))
            self.assertFalse((layout.data / "marshmallow/notes").exists())
            self.assertFalse((layout.config / "marshmallow/files").exists())
            photo_argv = [sys.executable, "-E", "-s", "-B", "-m", "apps.native", "photos", "--check-runtime"]
            photo = subprocess.run(photo_argv, cwd=layout.bundle, env=env,
                                   capture_output=True, text=True, timeout=30)
            self.assertEqual(photo.returncode, 0, photo.stdout + photo.stderr)
            self.assertIn("runtime check: ok", photo.stdout)
            pdf_mode = os.environ.get("MALLOW_TEST_PDF", "")
            if pdf_mode:
                self.assertIn(pdf_mode, ("absent", "present"))
                if pdf_mode == "absent":
                    self.assertIsNone(importlib.util.find_spec("pypdfium2"))
                    self.assertIsNone(importlib.util.find_spec("PIL"))
                pdf = subprocess.run([*argv[:-2], "pdf", "--check-runtime"], cwd=layout.bundle,
                                     env=env, capture_output=True, text=True, timeout=30)
                if pdf_mode == "absent":
                    self.assertEqual(pdf.returncode, 1, pdf.stdout + pdf.stderr)
                    self.assertIn("pdf: pypdfium2", pdf.stderr)
                    self.assertNotIn("Traceback", pdf.stderr)
                else:
                    self.assertEqual(pdf.returncode, 0, pdf.stdout + pdf.stderr)
                    self.assertIn("runtime check: ok", pdf.stdout)
            for env_key, apps, module in (
                ("MALLOW_TEST_REFERENCE", ("reference",), "PIL"),
                ("MALLOW_TEST_MEDIA", ("video", "music"), "PySide6.QtMultimedia"),
            ):
                mode = os.environ.get(env_key, "")
                if not mode:
                    continue
                self.assertIn(mode, ("absent", "present"))
                if mode == "absent":
                    self.assertIsNone(importlib.util.find_spec(module))
                for app_name in apps:
                    check = subprocess.run([*argv[:-2], app_name, "--check-runtime"],
                                           cwd=layout.bundle, env=env, capture_output=True, text=True, timeout=30)
                    self.assertEqual(check.returncode, 0 if mode == "present" else 1,
                                     check.stdout + check.stderr)
                    if mode == "present":
                        self.assertIn("runtime check: ok", check.stdout)
                    else:
                        self.assertIn(app_name + ":", check.stderr)
                        self.assertNotIn("Traceback", check.stderr)
            for data_file in ("music/library.sqlite3", "reference/boards.sqlite3"):
                self.assertFalse((layout.data / "marshmallow" / data_file).exists())
            self.assertEqual(session.recorded(session.signature(layout.bundle)), before)


if __name__ == "__main__":
    unittest.main()
