"""Offline fixtures for the read-only process snapshot."""
import os
from pathlib import Path
import tempfile
import unittest

from apps.native.processes import read_processes, parse_stat, filter_processes


def stat(pid, name, rss=2, state="S", start=100):
    fields = [state] + ["0"] * 21
    fields[19] = str(start)
    fields[21] = str(rss)
    return f"{pid} ({name}) " + " ".join(fields) + "\n"


class ProcessTests(unittest.TestCase):
    def test_stat_name_and_units(self):
        self.assertEqual(parse_stat(stat(42, "A ) B\nC", 3), 42, 4096),
                         {"pid": 42, "name": "A ) B C", "state": "S", "rssBytes": 12288})

    def test_invalid_stat(self):
        for value in (stat(41, "wrong"), stat(42, "bad", -1), stat(42, "bad", state="?"), "42 (bad) S"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_stat(value, 42, 4096)

    def test_snapshot_filters_and_sort(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid, name, rss in ((1, "First", 4), (2, "Second", 8), (3, "Third", 8)):
                path = root / str(pid)
                path.mkdir()
                (path / "stat").write_text(stat(pid, name, rss))
            (root / "4").mkdir()
            (root / "5").mkdir()
            (root / "5" / "stat").write_text("invalid")
            (root / "6").symlink_to(root / "1", target_is_directory=True)
            result = read_processes(root, uid=os.getuid(), page_size=4096, row_limit=2)
            self.assertEqual([r["pid"] for r in result["rows"]], [2, 3])
            self.assertEqual(result["skipped"], 3)
            self.assertTrue(result["limited"])
            foreign = read_processes(root, uid=os.getuid() + 1, page_size=4096)
            self.assertEqual(foreign["rows"], [])

    def test_scan_limit_and_missing_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid in range(1, 4):
                (root / str(pid)).mkdir()
            self.assertTrue(read_processes(root, scan_limit=1)["limited"])
            with self.assertRaises(OSError):
                read_processes(root / "missing")

    def test_search(self):
        rows = [{"pid": 12, "name": "Blender"}, {"pid": 123, "name": "Cafe\u0301"}]
        self.assertEqual(filter_processes(rows, "BLEND"), rows[:1])
        self.assertEqual(filter_processes(rows, "123"), rows[1:])
        self.assertEqual(filter_processes(rows, "Café"), rows[1:])
        self.assertEqual(filter_processes(rows, " "), rows)
        self.assertEqual(filter_processes(rows, "missing"), [])


if __name__ == "__main__":
    unittest.main()
