# SPDX-License-Identifier: MIT
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.catalog import Catalog
from apps.compat.core import make_plan
from apps.native.compat_discovery import discover, register_discovered
from apps.native.compat_launcher import DESKTOP_ID, desktop_entry, manage_launcher
from apps.native.task_launcher import DESKTOP_ID as TASK_ID, desktop_entry as task_entry, manage_entry


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        binary = self.root / "engine"
        binary.write_bytes(b"fixture")
        binary.chmod(0o700)
        self.store = Catalog(self.root / "registry",
                             planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(binary)))
        self.flat = {"status": "snapshot", "sources": {"user": {"status": "ok"}, "system": {"status": "ok"}},
                     "apps": [{"engine": "flatpak-user", "target": "app/org.kde.krita/x86_64/stable", "app_id": "org.kde.krita"},
                              {"engine": "flatpak-system", "target": "app/org.kde.krita/x86_64/stable", "app_id": "org.kde.krita"}]}
        self.android = {"status": "reported-apps", "apps": [{"engine": "android", "target": "com.example.app",
                        "app_id": "com.example.app", "name": "Example"}]}

    def test_exact_scope_and_no_registration_on_discovery(self):
        result = discover("flatpak", flat=lambda: self.flat)
        self.assertEqual(len(result["apps"]), 2)
        self.assertEqual({row["engine"] for row in result["apps"]}, {"flatpak-user", "flatpak-system"})
        self.assertFalse(self.store.root.exists())
        self.assertEqual(discover("android", android=lambda: self.android)["apps"][0]["name"], "Example")

    def test_register_requeries_and_deduplicates_exact_scope(self):
        first = self.flat["apps"][0]
        query = lambda _: discover("flatpak", flat=lambda: self.flat)
        with patch("apps.compat.core.subprocess.run") as run:
            a = register_discovered(self.store, "flatpak", first["engine"], first["target"], query=query)
            b = register_discovered(self.store, "flatpak", first["engine"], first["target"], query=query)
            self.assertEqual(a["id"], b["id"])
            self.assertTrue(b["existing"])
            second = self.flat["apps"][1]
            c = register_discovered(self.store, "flatpak", second["engine"], second["target"], query=query)
            self.assertNotEqual(c["id"], a["id"])
            self.assertEqual(len(self.store.list()["apps"]), 2)
            run.assert_not_called()

    def test_stale_or_invalid_candidate_refused(self):
        with self.assertRaises(ValueError):
            register_discovered(self.store, "android", "android", "com.example.app",
                                query=lambda _: {"apps": [], "status": "session-not-confirmed-running"})
        with self.assertRaises(ValueError):
            register_discovered(self.store, "android", "java", "/tmp/app.jar",
                                query=lambda _: {"apps": []})
        self.assertFalse(self.store.root.exists())

    def test_launcher_lifecycle_is_separate_and_non_destructive(self):
        entry = desktop_entry(Path("/opt/marshmallow"), Path("/usr/bin/python3"))
        self.assertIn(b"-m apps.native compat\n", entry)
        data = self.root / "data"
        task = task_entry(Path("/opt/marshmallow"), Path("/usr/bin/python3"))
        self.assertEqual(manage_entry(data, task, "register"), "registered")
        self.assertEqual(manage_launcher(data, entry, "register"), "registered")
        app = data / "applications" / DESKTOP_ID
        self.assertEqual(app.read_bytes(), entry)
        self.assertEqual(manage_launcher(data, entry, "status"), "registered")
        self.assertEqual(manage_launcher(data, entry, "register"), "registered")
        self.assertEqual(manage_launcher(data, entry, "remove"), "absent")
        self.assertFalse(app.exists())
        self.assertEqual(manage_launcher(data, entry, "register"), "registered")
        app.write_bytes(b"user edited")
        self.assertEqual(manage_launcher(data, entry, "remove"), "conflict")
        self.assertEqual(app.read_bytes(), b"user edited")
        self.assertEqual((data / "applications" / TASK_ID).read_bytes(), task)


if __name__ == "__main__":
    unittest.main()
