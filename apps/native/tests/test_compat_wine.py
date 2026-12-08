# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.catalog import Catalog
from apps.compat.core import make_plan
from apps.native.compat_wine import discover_wine, register_wine
from apps.native.compat_launcher import app_desktop_entry, app_desktop_id, manage_app_launcher


class WineDiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prefix = self.root / "prefix"
        self.programs = self.prefix / "drive_c/Program Files/Example"
        self.programs.mkdir(parents=True)
        self.binary = self.root / "wine"
        self.binary.write_bytes(b"fixture")
        self.binary.chmod(0o700)
        self.store = Catalog(self.root / "registry",
            planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(self.binary)))

    def pe(self, name):
        path = self.programs / name
        header = bytearray(128)
        header[:2] = b"MZ"
        header[60:64] = (64).to_bytes(4, "little")
        header[64:68] = b"PE\0\0"
        path.write_bytes(header)
        return path

    def test_bounded_program_files_only_and_no_symlinks(self):
        app = self.pe("app.exe")
        (self.programs / "fake.exe").write_bytes(b"MZ")
        (self.programs / "link.exe").symlink_to(app)
        os.mkfifo(self.programs / "pipe.exe")
        (self.prefix / "drive_c/Program Files/link").symlink_to(self.root)
        outside = self.prefix / "drive_c/windows"
        outside.mkdir()
        (outside / "system.exe").write_bytes(app.read_bytes())
        with patch("apps.compat.core.subprocess.run") as run:
            result = discover_wine(str(self.prefix))
            self.assertEqual([row["target"] for row in result["apps"]], [str(app)])
            self.assertFalse(self.store.root.exists())
            run.assert_not_called()
        self.assertTrue(discover_wine(str(self.prefix), limit=1)["limited"])

    def test_registration_rejects_changed_file_and_deduplicates(self):
        app = self.pe("app.exe")
        row = discover_wine(str(self.prefix))["apps"][0]
        first = register_wine(self.store, row)
        self.assertEqual(register_wine(self.store, row)["id"], first["id"])
        app.write_bytes(app.read_bytes() + b"changed")
        with self.assertRaises(ValueError):
            register_wine(self.store, row)
        self.assertEqual(len(self.store.list()["apps"]), 1)

    def test_reject_prefix_symlink_and_unsafe_paths(self):
        self.pe("app.exe")
        link = self.root / "alias"
        link.symlink_to(self.prefix)
        for path in (str(link), "relative", str(self.root / "missing")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                discover_wine(path)

    def test_app_launcher_contains_only_catalog_id_not_target(self):
        self.pe("app.exe")
        row = register_wine(self.store, discover_wine(str(self.prefix))["apps"][0])
        entry = app_desktop_entry(Path("/opt/marshmallow"), Path("/usr/bin/python3"), row["id"], "Example")
        self.assertIn(("-m apps.native compat --app-id " + row["id"] + "\n").encode(), entry)
        self.assertNotIn(str(self.prefix).encode(), entry)
        data = self.root / "data"
        path = data / "applications" / app_desktop_id(row["id"])
        self.assertEqual(manage_app_launcher(data, entry, row["id"], "register"), "registered")
        self.assertEqual(manage_app_launcher(data, entry, row["id"], "status"), "registered")
        path.write_bytes(b"custom")
        self.assertEqual(manage_app_launcher(data, entry, row["id"], "remove"), "conflict")
        self.assertEqual(path.read_bytes(), b"custom")
        with self.assertRaises(ValueError):
            app_desktop_id("../escape")
        with self.assertRaises(ValueError):
            app_desktop_entry(Path("/opt/marshmallow"), Path("/usr/bin/python3"), row["id"], "bad\nExec=sh")


if __name__ == "__main__":
    unittest.main()
