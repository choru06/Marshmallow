# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native.files import scan_directory
from apps.native.files_compat import compat_candidate, inspect_compat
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


if __name__ == "__main__":
    unittest.main()
