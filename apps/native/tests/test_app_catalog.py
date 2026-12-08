"""Catalog, availability and native CLI contracts."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[3]
SHIPPED = {
    "files", "notes", "calendar", "tasks", "calculator", "video", "music",
    "processes", "reference", "archive", "reader", "photos", "pdf", "fonts",
}


class CatalogTests(unittest.TestCase):
    def test_list_apps_works_without_qt_and_excludes_development_and_compat(self):
        # -S excludes site packages, including PySide6, even in the Qt test venv.
        listed = subprocess.run(
            [sys.executable, "-S", "-B", "-m", "apps.native", "--list-apps"],
            cwd=ROOT, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(listed.returncode, 0, listed.stderr)
        # Disk/Clipboard can be present when running with both feature ports.
        included = {name for name, filename in (("clipboard", "ClipboardManager.qml"), ("disk", "DiskAnalyzer.qml"))
                    if (ROOT / "apps/native/qml" / filename).is_file()}
        self.assertEqual({line.split()[0] for line in listed.stdout.splitlines()}, SHIPPED | included)

    def test_compat_app_id_keeps_its_existing_scope(self):
        denied = subprocess.run(
            [sys.executable, "-S", "-B", "-m", "apps.native", "files", "--app-id", "a" * 32],
            cwd=ROOT, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(denied.returncode, 2, denied.stderr)
        self.assertIn("호환 앱 센터", denied.stderr)

    def test_pending_products_require_their_complete_payload(self):
        from apps.native.app_catalog import CATALOG
        for name, qml, sources in (
            ("clipboard", "ClipboardManager.qml", ("clipboard_host.py", "clipboard_history.py")),
            ("disk", "DiskAnalyzer.qml", ("disk_host.py", "disk_scan.py", "qml/DiskBreakdown.qml")),
        ):
            with self.subTest(app=name), TemporaryDirectory() as tmp:
                repo = Path(tmp)
                native = repo / "apps/native"
                (native / "qml").mkdir(parents=True)
                (native / "qml" / qml).touch()
                self.assertFalse(CATALOG[name].is_available(repo))
                for source in sources:
                    (native / source).touch()
                self.assertTrue(CATALOG[name].is_available(repo))
                (native / sources[0]).unlink()
                (native / sources[0]).symlink_to(native / sources[1])
                self.assertFalse(CATALOG[name].is_available(repo))
