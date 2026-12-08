# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import tempfile
import unittest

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
