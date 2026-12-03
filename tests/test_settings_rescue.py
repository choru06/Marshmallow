#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""SettingsSchema.rescueHelper: never lose an unreadable settings file, keep a last-good copy."""
from pathlib import Path
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
# The helper ships as text inside SettingsSchema.js; Config runs it with python3 -c.
HELPER_SOURCE = subprocess.run(
    ["node", "-e", 'process.stdout.write(require(process.argv[1])("SettingsSchema.js").rescueHelper)',
     str(ROOT / "tests/qml_js_loader.js")], capture_output=True, text=True, check=True).stdout
GOOD = '{"schemaVersion": 5, "memo": "소중한 메모", "tasks": [{"id": "a", "text": "할 일", "done": false}]}\n'


class SettingsRescue(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="mm-rescue-")
        self.path = Path(self.folder.name) / "marshmallow-touch.json"

    def tearDown(self):
        for item in Path(self.folder.name).iterdir():
            item.chmod(0o600)
        self.folder.cleanup()

    def run_helper(self, command):
        result = subprocess.run([sys.executable, "-B", "-c", HELPER_SOURCE, command, str(self.path), "5"],
                                capture_output=True, text=True, timeout=20)
        reply = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(reply["ok"], result.returncode == 0)
        return reply

    def mode(self, path):
        return stat.S_IMODE(Path(path).stat().st_mode)

    def broken(self):
        return sorted(Path(self.folder.name).glob("marshmallow-touch.json.broken-*"))

    def test_backup_copies_only_a_valid_file_privately(self):
        self.path.write_text(GOOD, encoding="utf-8")
        self.assertTrue(self.run_helper("backup")["ok"])
        backup = Path(str(self.path) + ".last-good")
        self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)
        self.assertEqual(self.mode(backup), 0o600)
        for damaged in ('{"memo": "x",}', "", "[1]", '{"schemaVersion": 6}', '{"schemaVersion": true}'):
            self.path.write_text(damaged, encoding="utf-8")
            self.assertFalse(self.run_helper("backup")["ok"], damaged)
            self.assertEqual(backup.read_text(encoding="utf-8"), GOOD, "a damaged file never replaces the good copy")
        status = self.run_helper("status")
        self.assertTrue(status["lastGood"])
        self.assertTrue(status["savedAt"])

    def test_quarantine_moves_the_file_unchanged_and_bounds_the_copies(self):
        for index in range(7):
            self.path.write_text('{"broken": %d,' % index, encoding="utf-8")
            reply = self.run_helper("quarantine")
            self.assertTrue(reply["path"].startswith(str(self.path) + ".broken-"))
            self.assertFalse(self.path.exists())
            self.assertEqual(Path(reply["path"]).read_text(encoding="utf-8"), '{"broken": %d,' % index)
            self.assertEqual(self.mode(reply["path"]), 0o600)
        copies = self.broken()
        self.assertEqual(len(copies), 5)
        self.assertEqual(copies[-1].read_text(encoding="utf-8"), '{"broken": 6,', "the newest copy always stays")
        self.assertEqual(self.run_helper("quarantine")["path"], "", "nothing to move")

    def test_unreadable_file_is_moved_aside_not_read(self):
        if os.geteuid() == 0:
            self.skipTest("root reads any file")
        self.path.write_text(GOOD, encoding="utf-8")
        self.path.chmod(0)
        reply = self.run_helper("quarantine")
        moved = Path(reply["path"])
        moved.chmod(0o600)
        self.assertEqual(moved.read_text(encoding="utf-8"), GOOD)

    def test_restore_puts_the_last_good_copy_back_and_keeps_the_damaged_one(self):
        self.assertFalse(self.run_helper("restore")["ok"], "no backup yet")
        self.path.write_text(GOOD, encoding="utf-8")
        self.run_helper("backup")
        self.path.write_text("", encoding="utf-8")
        reply = self.run_helper("restore")
        self.assertEqual(self.path.read_text(encoding="utf-8"), GOOD)
        self.assertEqual(Path(reply["path"]).read_text(encoding="utf-8"), "")
        self.assertEqual(self.mode(self.path), 0o600)
        self.assertEqual(sorted(p.name for p in Path(self.folder.name).iterdir() if p.name.startswith(".marshmallow-rescue")), [])

    def test_bad_usage_is_refused(self):
        result = subprocess.run([sys.executable, "-B", "-c", HELPER_SOURCE, "delete", str(self.path)],
                                capture_output=True, text=True, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(json.loads(result.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
