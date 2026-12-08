# SPDX-License-Identifier: MIT
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import stat

spec = importlib.util.spec_from_file_location("snap_zone_profile", Path(__file__).resolve().parents[1] / "companion-shell" / "snap_zone_profile.py")
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)


class ZoneProfileTests(unittest.TestCase):
    def test_roundtrip_stale_revision_and_untouched_main_file(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "marshmallow-snap-zones.toml"
            main = Path(root) / "compositor.toml"
            main.write_text("drag_snap = false\n")
            rows = [{"name": "main", "bounds": [0, 0, 7000, 10000]}]
            self.assertEqual(profile.read(path), ([], "missing"))
            _, revision = profile.save(path, rows, "missing")
            self.assertEqual(profile.read(path), (rows, revision))
            with self.assertRaisesRegex(ValueError, "conflict"):
                profile.save(path, [], "missing")
            self.assertEqual(profile.read(path), (rows, revision))
            profile.save(path, [], revision)
            self.assertEqual(profile.read(path)[0], [])
            self.assertEqual(main.read_text(), "drag_snap = false\n")

    def test_independent_slots_and_active_profile(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            active = base / "marshmallow-snap-zones.toml"
            rows = [{"name": "main", "bounds": [0, 0, 7000, 10000]}]
            other = [{"name": "left", "bounds": [0, 0, 5000, 10000]}]
            profile.save(active, rows, "missing")
            creative = profile.slot_path(base, "creative")
            development = profile.slot_path(base, "development")
            _, revision = profile.save(creative, rows, "missing")
            profile.save(development, other, "missing")
            self.assertEqual(profile.read(creative), (rows, revision))
            self.assertEqual(profile.read(development)[0], other)
            self.assertEqual(profile.read(active)[0], rows)
            with self.assertRaisesRegex(ValueError, "conflict"):
                profile.save(creative, other, "missing")
            self.assertEqual(profile.read(creative)[0], rows)
            profile.save(creative, [], revision)
            self.assertEqual(profile.slot_statuses(base)[0]["count"], 0)
            self.assertNotEqual(profile.slot_statuses(base)[0]["revision"], "missing")
            self.assertEqual(profile.slot_statuses(base)[2]["revision"], "missing")

    def test_cli_switches_only_explicitly_saved_active_snapshot(self):
        with tempfile.TemporaryDirectory() as root:
            env = dict(os.environ, XDG_CONFIG_HOME=root)
            rows = [{"name": "main", "bounds": [0, 0, 7000, 10000]}]

            def invoke(*args, draft=None):
                payload = dict(env)
                if draft is not None:
                    payload["MARSHMALLOW_ZONE_DRAFT"] = json.dumps(draft)
                result = subprocess.run([sys.executable, "-B", profile.__file__, *args],
                                        env=payload, check=True, capture_output=True, text=True, timeout=5)
                return json.loads(result.stdout)

            self.assertEqual(invoke("read")["revision"], "missing")
            self.assertEqual(invoke("slots")["slots"][0]["revision"], "missing")
            self.assertFalse(invoke("slot-read", "creative")["ok"])
            saved = invoke("slot-save", "creative", draft={"rows": rows, "revision": "missing"})
            self.assertTrue(saved["ok"])
            self.assertNotIn("slots", saved)
            loaded = invoke("slot-read", "creative")
            self.assertEqual(loaded["rows"], rows)
            self.assertEqual(loaded["revision"], saved["revision"])
            self.assertNotIn("slots", loaded)
            self.assertEqual(invoke("slots")["slots"][0],
                             {"id": "creative", "revision": loaded["revision"], "count": 1})
            self.assertEqual(invoke("read")["rows"], [])
            self.assertEqual(invoke("slot-save", "creative", draft={"rows": [], "revision": "missing"})["error"], "conflict")
            activated = invoke("save", draft={"rows": loaded["rows"], "revision": "missing"})
            self.assertTrue(activated["ok"])
            self.assertNotIn("slots", activated)
            self.assertEqual(invoke("read")["rows"], rows)
            self.assertFalse(invoke("slot-save", "../escape", draft={"rows": [], "revision": "missing"})["ok"])

    def test_slot_namespace_and_corrupt_slot_are_isolated(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            for slot in ("../outside", "/tmp/other", "CREATIVE", "", None):
                with self.assertRaises(ValueError):
                    profile.slot_path(base, slot)
            creative = profile.slot_path(base, "creative")
            creative.write_text("bad format")
            states = profile.slot_statuses(base)
            self.assertIsNone(states[0]["revision"])
            self.assertEqual(states[1]["revision"], "missing")
            self.assertEqual(creative.read_text(), "bad format")

    def test_invalid_rows_and_noncanonical_files_fail_closed(self):
        for rows in [[{"name": "bad name", "bounds": [0,0,10000,10000]}],
                     [{"name": "x", "bounds": [0,0,0,10000]}],
                     [{"name": "x", "bounds": [False,0,10000,10000]}]]:
            with self.assertRaises(ValueError):
                profile.encode(rows)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            path.write_text("version = 2\n[snap_zones]\n")
            with self.assertRaises(ValueError):
                profile.save(path, [], "missing")
            self.assertEqual(path.read_text(), "version = 2\n[snap_zones]\n")
            target = Path(root) / "target"
            target.write_text("private")
            path.unlink()
            path.symlink_to(target)
            with self.assertRaises(OSError):
                profile.read(path)
            self.assertEqual(target.read_text(), "private")

    def test_save_syncs_directory_after_atomic_publication(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            rows = [{"name": "main", "bounds": [0, 0, 7000, 10000]}]
            events = []
            fsync, replace = os.fsync, os.replace

            def sync(fd):
                events.append("directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file")
                fsync(fd)

            def publish(source, target):
                events.append("replace")
                replace(source, target)

            with patch.object(os, "fsync", side_effect=sync), patch.object(os, "replace", side_effect=publish):
                _, revision = profile.save(path, rows, "missing")
            self.assertEqual(events, ["file", "replace", "directory"])
            self.assertEqual(profile.read(path), (rows, revision))

    def test_save_preserves_external_change_during_staging(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            rows = [{"name": "main", "bounds": [0, 0, 7000, 10000]}]
            other = [{"name": "other", "bounds": [0, 0, 5000, 10000]}]
            _, revision = profile.save(path, rows, "missing")
            fsync = os.fsync

            def sync(fd):
                fsync(fd)
                if stat.S_ISREG(os.fstat(fd).st_mode):
                    path.write_bytes(profile.encode(other))

            with patch.object(os, "fsync", side_effect=sync):
                with self.assertRaisesRegex(ValueError, "conflict"):
                    profile.save(path, [], revision)
            self.assertEqual(path.read_bytes(), profile.encode(other))
            self.assertEqual(list(Path(root).glob(".snap-zones-*")), [])

    def test_lock_must_be_private_single_link_and_not_replaced(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            lock = path.with_suffix(".lock")
            lock.touch(mode=0o600)
            lock.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "invalid profile lock"):
                profile.save(path, [], "missing")
            lock.chmod(0o600)
            alias = lock.with_name("alias")
            os.link(lock, alias)
            with self.assertRaisesRegex(ValueError, "invalid profile lock"):
                profile.save(path, [], "missing")
            alias.unlink()
            fsync = os.fsync

            def sync(fd):
                fsync(fd)
                if stat.S_ISREG(os.fstat(fd).st_mode):
                    replacement = lock.with_name("replacement")
                    replacement.touch(mode=0o600)
                    os.replace(replacement, lock)

            with patch.object(os, "fsync", side_effect=sync):
                with self.assertRaisesRegex(ValueError, "invalid profile lock"):
                    profile.save(path, [], "missing")
            self.assertFalse(path.exists())
            self.assertEqual(list(Path(root).glob(".snap-zones-*")), [])

    def test_sync_failure_is_not_reported_as_success(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            rows = [{"name": "main", "bounds": [0, 0, 7000, 10000]}]
            _, revision = profile.save(path, rows, "missing")
            fsync = os.fsync
            for failure in ("file", "directory"):
                with self.subTest(failure=failure):
                    descriptors = []

                    def sync(fd):
                        kind = "directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file"
                        if kind == failure:
                            descriptors.append(fd)
                            raise OSError("sync failed")
                        fsync(fd)

                    with patch.object(os, "fsync", side_effect=sync):
                        with self.assertRaisesRegex(OSError, "sync failed"):
                            profile.save(path, [], revision)
                    self.assertEqual(list(Path(root).glob(".snap-zones-*")), [])
                    self.assertEqual(len(descriptors), 1)
                    with self.assertRaises(OSError):
                        os.fstat(descriptors[0])
                    # A directory sync error can occur after publication;
                    # the helper reports failure and a fresh read sees reality.
                    self.assertEqual(profile.read(path)[0], rows if failure == "file" else [])


if __name__ == "__main__":
    unittest.main()
