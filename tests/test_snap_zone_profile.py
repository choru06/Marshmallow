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

    def test_competing_first_save_does_not_overwrite_external_file(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            external = profile.encode([{"name": "external", "bounds": [0, 0, 10000, 10000]}])
            sync = os.fsync
            def compete(fd):
                sync(fd)
                if stat.S_ISREG(os.fstat(fd).st_mode):
                    path.write_bytes(external)
            with patch.object(profile.os, "fsync", side_effect=compete):
                with self.assertRaisesRegex(ValueError, "conflict"):
                    profile.save(path, [], "missing")
            self.assertEqual(path.read_bytes(), external)
            self.assertEqual(list(Path(root).glob(".snap-zones-*")), [])

    def test_first_publication_is_atomic_against_late_competitor(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            external = profile.encode([{"name": "external", "bounds": [0, 0, 10000, 10000]}])
            link = os.link
            def compete(*args, **kwargs):
                path.write_bytes(external)
                return link(*args, **kwargs)
            with patch.object(profile.os, "link", side_effect=compete):
                with self.assertRaisesRegex(ValueError, "conflict"):
                    profile.save(path, [], "missing")
            self.assertEqual(path.read_bytes(), external)
            self.assertEqual(list(Path(root).glob(".snap-zones-*")), [])

    def test_external_replacement_after_staging_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            _, revision = profile.save(path, [], "missing")
            original = path.read_bytes()
            replacement = Path(root) / "external"
            replacement.write_bytes(original)
            identity = replacement.stat().st_ino
            sync = os.fsync
            def compete(fd):
                sync(fd)
                if stat.S_ISREG(os.fstat(fd).st_mode):
                    os.replace(replacement, path)
            with patch.object(profile.os, "fsync", side_effect=compete):
                with self.assertRaisesRegex(ValueError, "conflict"):
                    profile.save(path, [{"name": "main", "bounds": [0, 0, 5000, 10000]}], revision)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(path.stat().st_ino, identity)
            self.assertEqual(list(Path(root).glob(".snap-zones-*")), [])

    def test_in_place_external_edit_after_staging_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            rows = [{"name": "main", "bounds": [0, 0, 7000, 10000]}]
            _, revision = profile.save(path, rows, "missing")
            original = path.stat()
            external = profile.encode([{"name": "edit", "bounds": [0, 0, 7000, 10000]}])
            sync = os.fsync

            def compete(fd):
                sync(fd)
                if stat.S_ISREG(os.fstat(fd).st_mode):
                    path.write_bytes(external)
                    os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns + 1_000_000_000))

            with patch.object(profile.os, "fsync", side_effect=compete):
                with self.assertRaisesRegex(ValueError, "conflict"):
                    profile.save(path, [], revision)
            self.assertEqual(path.read_bytes(), external)
            self.assertEqual(path.stat().st_ino, original.st_ino)
            self.assertEqual(list(Path(root).glob(".snap-zones-*")), [])

    def test_save_syncs_file_then_directory_after_publication(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            observations = []
            sync = os.fsync
            def observed(fd):
                observations.append((stat.S_ISDIR(os.fstat(fd).st_mode), path.exists(),
                                     len(list(Path(root).glob(".snap-zones-*")))))
                sync(fd)
            with patch.object(profile.os, "fsync", side_effect=observed):
                _, revision = profile.save(path, [], "missing")
            self.assertEqual(observations, [(False, False, 1), (True, True, 0)])
            observations.clear()
            with patch.object(profile.os, "fsync", side_effect=observed):
                profile.save(path, [{"name": "main", "bounds": [0, 0, 5000, 10000]}], revision)
            self.assertEqual(observations, [(False, True, 1), (True, True, 0)])

    def test_replaced_config_directory_does_not_receive_staged_profile(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root) / "config"
            base.mkdir()
            path = base / "profile.toml"
            moved = Path(root) / "old-config"
            sync = os.fsync
            def compete(fd):
                sync(fd)
                if stat.S_ISREG(os.fstat(fd).st_mode):
                    base.rename(moved)
                    base.mkdir()
            with patch.object(profile.os, "fsync", side_effect=compete):
                with self.assertRaisesRegex(ValueError, "conflict"):
                    profile.save(path, [], "missing")
            self.assertFalse(path.exists())
            self.assertFalse((moved / path.name).exists())
            self.assertEqual(list(moved.glob(".snap-zones-*")), [])

    def test_lock_must_be_private_and_single_link(self):
        with tempfile.TemporaryDirectory() as root:
            for kind in ("public", "hard-linked"):
                with self.subTest(lock=kind):
                    path = Path(root) / f"{kind}.toml"
                    lock = path.with_suffix(".lock")
                    lock.touch(mode=0o600)
                    if kind == "public":
                        lock.chmod(0o644)
                    else:
                        os.link(lock, lock.with_name("alias"))
                    with self.assertRaisesRegex(ValueError, "invalid profile lock"):
                        profile.save(path, [], "missing")
                    self.assertFalse(path.exists())

    def test_replaced_lock_after_staging_prevents_publication(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            lock = path.with_suffix(".lock")
            sync = os.fsync

            def compete(fd):
                sync(fd)
                if stat.S_ISREG(os.fstat(fd).st_mode):
                    lock.rename(lock.with_name("old.lock"))
                    lock.touch(mode=0o600)

            with patch.object(profile.os, "fsync", side_effect=compete):
                with self.assertRaisesRegex(ValueError, "invalid profile lock"):
                    profile.save(path, [], "missing")
            self.assertFalse(path.exists())
            self.assertEqual(list(Path(root).glob(".snap-zones-*")), [])

    def test_stage_sync_failure_preserves_existing_profile(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            _, revision = profile.save(path, [], "missing")
            original = path.read_bytes()
            sync = os.fsync
            failed_fds = []

            def fail_stage_sync(fd):
                if stat.S_ISREG(os.fstat(fd).st_mode):
                    failed_fds.append(fd)
                    raise OSError("file sync failed")
                sync(fd)

            with patch.object(profile.os, "fsync", side_effect=fail_stage_sync):
                with self.assertRaisesRegex(OSError, "file sync failed"):
                    profile.save(path, [{"name": "main", "bounds": [0, 0, 5000, 10000]}], revision)
            self.assertEqual(len(failed_fds), 1)
            with self.assertRaises(OSError):
                os.fstat(failed_fds[0])
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(root).glob(".snap-zones-*")), [])

    def test_directory_sync_failure_is_reported_after_publication(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            _, revision = profile.save(path, [], "missing")
            rows = [{"name": "main", "bounds": [0, 0, 7000, 10000]}]
            sync = os.fsync
            failed_fds = []

            def fail_directory_sync(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    failed_fds.append(fd)
                    raise OSError("directory sync failed")
                sync(fd)

            with patch.object(profile.os, "fsync", side_effect=fail_directory_sync):
                with self.assertRaisesRegex(OSError, "directory sync failed"):
                    profile.save(path, rows, revision)
            self.assertEqual(len(failed_fds), 1)
            with self.assertRaises(OSError):
                os.fstat(failed_fds[0])
            self.assertEqual(profile.read(path)[0], rows)
            self.assertEqual(list(Path(root).glob(".snap-zones-*")), [])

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


if __name__ == "__main__":
    unittest.main()
