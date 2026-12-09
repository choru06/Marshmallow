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
from unittest.mock import patch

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
        backup = Path(str(self.path) + ".last-good")
        for index in range(7):
            self.path.write_text('{"broken": %d,' % index, encoding="utf-8")
            backup.write_text(GOOD.replace("소중한", "%d번째" % index), encoding="utf-8")
            reply = self.run_helper("quarantine")
            self.assertTrue(reply["path"].startswith(str(self.path) + ".broken-"))
            self.assertFalse(self.path.exists())
            self.assertEqual(Path(reply["path"]).read_text(encoding="utf-8"), '{"broken": %d,' % index)
            self.assertEqual(self.mode(reply["path"]), 0o600)
            # A fresh start keeps the good copy beside the broken one, so later
            # saves of the fresh settings can never replace it.
            self.assertFalse(backup.exists())
            kept = Path(reply["path"] + ".last-good")
            self.assertEqual(reply["lastGood"], str(kept))
            self.assertIn("%d번째" % index, kept.read_text(encoding="utf-8"))
            self.assertEqual(self.mode(kept), 0o600)
        copies = [p for p in self.broken() if not p.name.endswith(".last-good")]
        self.assertEqual(len(copies), 5)
        self.assertEqual(len(self.broken()), 10, "each kept copy stays with its broken file")
        self.assertEqual(copies[-1].read_text(encoding="utf-8"), '{"broken": 6,', "the newest copy always stays")
        self.assertEqual(self.run_helper("quarantine")["path"], "", "nothing to move")

    def test_seed_creates_a_missing_copy_but_never_replaces_a_good_one(self):
        backup = Path(str(self.path) + ".last-good")
        self.path.write_text('{"schemaVersion": 5, "recentApps": ["firefox"]}\n', encoding="utf-8")
        self.assertTrue(self.run_helper("seed")["ok"])
        self.assertIn("firefox", backup.read_text(encoding="utf-8"))
        self.assertEqual(self.mode(backup), 0o600)
        backup.write_text(GOOD, encoding="utf-8")
        reply = self.run_helper("seed")
        self.assertTrue(reply["ok"])
        self.assertTrue(reply.get("kept"))
        self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)
        # A damaged copy is no copy: seeding replaces it.
        backup.write_text("{", encoding="utf-8")
        self.assertTrue(self.run_helper("seed")["ok"])
        self.assertIn("firefox", backup.read_text(encoding="utf-8"))

    def test_read_only_folder_moves_and_restores_nothing(self):
        if os.geteuid() == 0:
            self.skipTest("root writes anywhere")
        self.path.write_text(GOOD, encoding="utf-8")
        self.run_helper("backup")
        self.path.write_text('{"memo": ', encoding="utf-8")
        folder = Path(self.folder.name)
        folder.chmod(0o500)
        try:
            for command in ("quarantine", "restore", "backup"):
                reply = self.run_helper(command)
                self.assertFalse(reply["ok"], command)
                self.assertTrue(reply["error"], command)
                self.assertEqual(self.path.read_text(encoding="utf-8"), '{"memo": ', command)
            self.assertEqual(self.broken(), [])
        finally:
            folder.chmod(0o700)
        self.assertEqual(Path(str(self.path) + ".last-good").read_text(encoding="utf-8"), GOOD)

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
        self.assertEqual(Path(str(self.path) + ".last-good").read_text(encoding="utf-8"), GOOD, "the backup stays")
        self.assertEqual(sorted(p.name for p in Path(self.folder.name).iterdir() if p.name.startswith(".marshmallow-rescue")), [])
        # Restoring over a missing file (it was moved away by hand) works too.
        self.path.unlink()
        self.assertEqual(self.run_helper("restore")["path"], "")
        self.assertEqual(self.path.read_text(encoding="utf-8"), GOOD)

    def test_restore_never_removes_original_before_atomic_replace(self):
        backup = Path(str(self.path) + ".last-good")
        self.path.write_text("damaged", encoding="utf-8")
        backup.write_text(GOOD, encoding="utf-8")
        helper = {"__name__": "settings_rescue"}
        exec(HELPER_SOURCE, helper)

        def interrupted(source, target):
            self.assertEqual(self.path.read_text(encoding="utf-8"), "damaged")
            self.assertEqual(len(self.broken()), 1)
            self.assertEqual(self.broken()[0].read_text(encoding="utf-8"), "damaged")
            raise OSError("simulated interruption")

        with patch.object(os, "replace", side_effect=interrupted):
            with self.assertRaises(OSError):
                helper["restore"](str(self.path), 5)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "damaged")
        self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)

    def test_restore_refuses_observed_live_file_change_during_archival(self):
        backup = Path(str(self.path) + ".last-good")
        backup.write_text(GOOD, encoding="utf-8")
        for change in ("replace", "edit"):
            with self.subTest(change=change):
                self.path.unlink(missing_ok=True)
                self.path.write_text("damaged", encoding="utf-8")
                helper = {"__name__": "settings_rescue"}
                exec(HELPER_SOURCE, helper)
                sync = helper["sync_parent"]
                changed = []

                def change_after_archive(path):
                    sync(path)
                    if not changed:
                        if change == "replace":
                            fresh = self.path.with_name("replacement")
                            fresh.write_text("new work", encoding="utf-8")
                            fresh.replace(self.path)
                        else:
                            self.path.write_text("new work", encoding="utf-8")
                        changed.append(True)

                with patch.dict(helper, {"sync_parent": change_after_archive}):
                    with self.assertRaisesRegex(OSError, "Settings changed"):
                        helper["restore"](str(self.path), 5)
                self.assertEqual(self.path.read_text(encoding="utf-8"), "new work")
                self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)
                self.assertFalse(list(self.path.parent.glob(".marshmallow-rescue-*")))

    def test_restore_missing_path_cannot_overwrite_newly_created_file(self):
        backup = Path(str(self.path) + ".last-good")
        backup.write_text(GOOD, encoding="utf-8")
        helper = {"__name__": "settings_rescue"}
        exec(HELPER_SOURCE, helper)
        exists = helper["exists"]

        def appear(path):
            found = exists(path)
            if path == str(self.path) and not found:
                self.path.write_text("new work", encoding="utf-8")
            return found

        with patch.dict(helper, {"exists": appear}):
            with self.assertRaises(FileExistsError):
                helper["restore"](str(self.path), 5)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "new work")
        self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)
        self.assertEqual(self.broken(), [])
        self.assertFalse(list(self.path.parent.glob(".marshmallow-rescue-*")))

    def test_backup_rejects_fifo_and_symlink_without_reading_target(self):
        os.mkfifo(self.path)
        self.assertFalse(self.run_helper("backup")["ok"])
        self.path.unlink()
        outside = self.path.with_name("other.json")
        outside.write_text(GOOD, encoding="utf-8")
        self.path.symlink_to(outside)
        self.assertFalse(self.run_helper("backup")["ok"])
        self.path.unlink()
        self.assertEqual(outside.read_text(encoding="utf-8"), GOOD)

    def test_prune_never_removes_unrelated_prefix_files(self):
        unrelated = self.path.with_name(self.path.name + ".broken-notes")
        unrelated.write_text("keep", encoding="utf-8")
        for _ in range(6):
            self.path.write_text("broken", encoding="utf-8")
            self.assertTrue(self.run_helper("quarantine")["ok"])
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "keep")

    def test_nonstandard_json_constants_never_replace_or_restore_backup(self):
        backup = Path(str(self.path) + ".last-good")
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token):
                invalid = '{"schemaVersion":5,"nested":[{"value":' + token + '}]}'
                backup.write_text(GOOD, encoding="utf-8")
                self.path.write_text(invalid, encoding="utf-8")
                self.assertFalse(self.run_helper("backup")["ok"])
                self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)
                backup.write_text(invalid, encoding="utf-8")
                self.assertFalse(self.run_helper("status")["lastGood"])
                self.path.write_text("damaged", encoding="utf-8")
                self.assertFalse(self.run_helper("restore")["ok"])
                self.assertEqual(self.path.read_text(encoding="utf-8"), "damaged")
                self.assertEqual(self.broken(), [])
                self.path.write_text(GOOD, encoding="utf-8")
                self.assertTrue(self.run_helper("seed")["ok"])
                self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)
        literal = '{"schemaVersion":5,"memo":"NaN Infinity -Infinity"}'
        self.path.write_text(literal, encoding="utf-8")
        self.assertTrue(self.run_helper("backup")["ok"])
        self.assertEqual(backup.read_text(encoding="utf-8"), literal)

    def test_quarantine_archives_backup_even_without_live_file(self):
        backup = Path(str(self.path) + ".last-good")
        backup.write_text(GOOD, encoding="utf-8")
        reply = self.run_helper("quarantine")
        self.assertTrue(reply["ok"])
        self.assertEqual(reply["path"], "")
        kept = Path(reply["lastGood"])
        self.assertIn(kept, self.broken())
        self.assertEqual(kept.read_text(encoding="utf-8"), GOOD)
        self.assertEqual(self.mode(kept), 0o600)
        self.assertFalse(backup.exists())
        self.path.write_text('{"schemaVersion":5}', encoding="utf-8")
        self.assertTrue(self.run_helper("seed")["ok"])
        self.assertEqual(kept.read_text(encoding="utf-8"), GOOD)

    def test_quarantine_backup_link_failure_keeps_both_original_names(self):
        import contextlib
        import io
        backup = Path(str(self.path) + ".last-good")
        self.path.write_text("damaged", encoding="utf-8")
        backup.write_text(GOOD, encoding="utf-8")
        helper = {"__name__": "settings_rescue"}
        exec(HELPER_SOURCE, helper)
        with patch.object(os, "link", side_effect=OSError("backup archive failed")), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(helper["main"](["helper", "quarantine", str(self.path), "5"]), 1)
        self.assertFalse(json.loads(out.getvalue())["ok"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "damaged")
        self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)
        self.assertEqual(self.broken(), [])

    def test_quarantine_live_rename_failure_keeps_backup_discoverable(self):
        backup = Path(str(self.path) + ".last-good")
        self.path.write_text("damaged", encoding="utf-8")
        backup.write_text(GOOD, encoding="utf-8")
        helper = {"__name__": "settings_rescue"}
        exec(HELPER_SOURCE, helper)
        with patch.object(os, "rename", side_effect=OSError("live archive failed")):
            self.assertEqual(helper["main"](["helper", "quarantine", str(self.path), "5"]), 1)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "damaged")
        self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)
        self.assertEqual(len(self.broken()), 1)
        self.assertEqual(self.broken()[0].read_text(encoding="utf-8"), GOOD)
        self.assertTrue(self.run_helper("status")["lastGood"])

    def test_quarantine_does_not_unlink_replaced_backup(self):
        backup = Path(str(self.path) + ".last-good")
        self.path.write_text("damaged", encoding="utf-8")
        backup.write_text(GOOD, encoding="utf-8")
        helper = {"__name__": "settings_rescue"}
        exec(HELPER_SOURCE, helper)
        rename = os.rename

        def replace_backup(source, target):
            rename(source, target)
            if Path(source) == self.path:
                fresh = backup.with_name("replacement")
                fresh.write_text("new backup", encoding="utf-8")
                os.replace(fresh, backup)

        with patch.object(os, "rename", side_effect=replace_backup):
            self.assertEqual(helper["main"](["helper", "quarantine", str(self.path), "5"]), 1)
        self.assertFalse(self.path.exists())
        self.assertEqual(backup.read_text(encoding="utf-8"), "new backup")
        self.assertCountEqual([p.read_text(encoding="utf-8") for p in self.broken()], [GOOD, "damaged"])

    def test_quarantine_inaccessible_folder_does_not_report_success(self):
        if os.geteuid() == 0:
            self.skipTest("root can inspect any folder")
        backup = Path(str(self.path) + ".last-good")
        self.path.write_text("damaged", encoding="utf-8")
        backup.write_text(GOOD, encoding="utf-8")
        folder = Path(self.folder.name)
        folder.chmod(0o600)
        try:
            self.assertFalse(self.run_helper("quarantine")["ok"])
        finally:
            folder.chmod(0o700)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "damaged")
        self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)
        self.assertEqual(self.broken(), [])

    def test_quarantine_interruption_at_each_durable_boundary(self):
        # Terminate an actual helper process after each directory fsync.
        # Until the last step, the normal backup name must remain usable.
        backup = Path(str(self.path) + ".last-good")
        for boundary in (1, 2, 3):
            with self.subTest(boundary=boundary):
                for item in self.broken():
                    item.unlink()
                self.path.write_text("damaged", encoding="utf-8")
                backup.write_text(GOOD, encoding="utf-8")
                source = HELPER_SOURCE.rsplit('if __name__ == "__main__":', 1)[0] + """
original_sync = sync_parent
count = 0
def interrupted_sync(path):
    global count
    original_sync(path)
    count += 1
    if count == int(sys.argv[3]):
        os._exit(77)
sync_parent = interrupted_sync
sys.exit(main([sys.argv[0], sys.argv[1], sys.argv[2], "5"]))
"""
                result = subprocess.run([sys.executable, "-B", "-c", source, "quarantine", str(self.path), str(boundary)],
                                        capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 77, result.stderr)
                self.assertEqual(self.run_helper("status")["lastGood"], boundary < 3)
                if boundary < 3:
                    self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)
                    self.assertTrue(self.run_helper("restore")["ok"])
                    self.assertEqual(self.path.read_text(encoding="utf-8"), GOOD)
                else:
                    self.assertFalse(self.path.exists())
                    self.assertFalse(backup.exists())
                    self.assertCountEqual([p.read_text(encoding="utf-8") for p in self.broken()], [GOOD, "damaged"])
                # Reset the fixture without writing through an archived link.
                self.path.unlink(missing_ok=True)
                backup.unlink(missing_ok=True)

    def test_prune_keeps_new_archive_even_if_clock_moves_backwards(self):
        helper = {"__name__": "settings_rescue"}
        exec(HELPER_SOURCE, helper)
        for day in range(1, 6):
            self.path.with_name(self.path.name + ".broken-209901%02d-000000-000000" % day).write_text("old")
        self.path.write_text("damaged", encoding="utf-8")
        reply = self.run_helper("quarantine")
        self.assertTrue(reply["ok"])
        self.assertIn(Path(reply["path"]), self.broken())
        self.assertEqual(len(self.broken()), 5)
        self.assertFalse(self.path.with_name(self.path.name + ".broken-20990101-000000-000000").exists())

    def test_seed_does_not_replace_unreadable_backup(self):
        if os.geteuid() == 0:
            self.skipTest("root reads any file")
        backup = Path(str(self.path) + ".last-good")
        backup.write_text(GOOD, encoding="utf-8")
        self.path.write_text('{"schemaVersion":5}', encoding="utf-8")
        backup.chmod(0)
        try:
            self.assertFalse(self.run_helper("status")["ok"])
            self.assertFalse(self.run_helper("seed")["ok"])
        finally:
            backup.chmod(0o600)
        self.assertEqual(backup.read_text(encoding="utf-8"), GOOD)

    def test_prepare_private_closes_fd_on_permission_failure(self):
        helper = {"__name__": "settings_rescue"}
        exec(HELPER_SOURCE, helper)
        descriptors = []

        def denied(fd, mode):
            descriptors.append(fd)
            raise OSError("chmod failed")

        with patch.object(os, "fchmod", side_effect=denied):
            with self.assertRaises(OSError):
                helper["prepare_private"](str(self.path), b"private")
        self.assertEqual(len(descriptors), 1)
        try:
            with self.assertRaises(OSError):
                os.fstat(descriptors[0])
        finally:
            # Do not leak a descriptor even when running against the old helper.
            try:
                os.close(descriptors[0])
            except OSError:
                pass
        self.assertEqual(list(Path(self.folder.name).iterdir()), [])

    def test_bad_usage_is_refused(self):
        result = subprocess.run([sys.executable, "-B", "-c", HELPER_SOURCE, "delete", str(self.path)],
                                capture_output=True, text=True, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(json.loads(result.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
