"""Read-only app menu report printed after a laptop install or update."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from apps.native import menu_report
from apps.native.app_catalog import available_apps
from apps.native.native_package import menu_entries

ROOT = Path(__file__).resolve().parents[3]
PYTHON = Path("/usr/bin/python3")


def present(module):
    return object()


class MenuReportTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="menu 한글 ")
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.bundle = self.home / "bundle"
        self.menu = self.home / "applications"
        self.menu.mkdir()
        self.entries = menu_entries(ROOT, self.bundle, PYTHON)

    def lines(self, *, menu_off=False, find=present):
        before = {path: path.read_bytes() for path in self.menu.iterdir() if path.is_file()}
        lines = menu_report.report(ROOT, self.bundle, PYTHON, self.menu, menu_off=menu_off, find=find)
        # The report never writes to the user's applications folder.
        self.assertEqual({path: path.read_bytes() for path in self.menu.iterdir() if path.is_file()}, before)
        return lines

    def test_registered_kept_and_absent_entries_are_told_apart(self):
        for desktop_id, data in self.entries.items():
            (self.menu / desktop_id).write_bytes(data)
        edited = self.menu / "org.marshmallow.notes.desktop"
        edited.write_bytes(self.entries[edited.name] + b"NoDisplay=true\n")
        linked = self.menu / "org.marshmallow.video.desktop"
        linked.unlink()
        linked.symlink_to(self.home / "elsewhere.desktop")
        folder = self.menu / "org.marshmallow.photos.desktop"
        folder.unlink()
        folder.mkdir()
        (self.menu / "org.marshmallow.music.desktop").unlink()
        lines = self.lines()
        summary = next(line for line in lines if line.startswith("[앱 메뉴]"))
        self.assertIn(f"{len(self.entries) - 4}개 등록", summary)
        self.assertIn("작업 관리자", summary)
        self.assertNotIn("메모", summary)
        for name in ("메모", "동영상", "사진"):
            self.assertTrue(any(line.startswith(f"[앱 메뉴 보존] 마시멜로 {name}:") for line in lines), lines)
        self.assertTrue(any(line.startswith("[앱 메뉴 없음] 마시멜로 음악:") for line in lines), lines)
        self.assertFalse(any("의존성" in line for line in lines), lines)

    def test_entry_state_reads_only_exact_regular_files(self):
        expected = b"[Desktop Entry]\n"
        path = self.menu / "a.desktop"
        self.assertEqual(menu_report.entry_state(path, expected), "absent")
        path.write_bytes(expected + b"x")
        self.assertEqual(menu_report.entry_state(path, expected), "kept")
        path.write_bytes(expected)
        self.assertEqual(menu_report.entry_state(path, expected), "registered")
        fifo = self.menu / "b.desktop"
        os.mkfifo(fifo)
        self.assertEqual(menu_report.entry_state(fifo, expected), "kept")
        dangling = self.menu / "c.desktop"
        dangling.symlink_to(self.home / "missing")
        self.assertEqual(menu_report.entry_state(dangling, expected), "kept")

    def test_missing_dependencies_name_each_app_and_never_install(self):
        def find(module):
            if module == "pypdfium2":
                raise ValueError("broken spec")
            return None if module in ("mutagen", "PySide6.QtQuick") else object()

        missing = menu_report.missing_dependencies(ROOT, find)
        self.assertEqual(missing[("mutagen", "mutagen==1.47.0")], ["음악"])
        self.assertEqual(missing[("pypdfium2", "pypdfium2==5.8.0")], ["PDF"])
        self.assertEqual(missing[menu_report.COMMON], ["내장 앱 공통"])
        self.assertNotIn(("PIL.Image", "Pillow==12.3.0"), missing)
        lines = self.lines(find=find)
        dependency = [line for line in lines if line.startswith("[앱 의존성 누락]")]
        self.assertEqual(len(dependency), 3, lines)
        self.assertTrue(all("설치하지 않았습니다" in line for line in dependency))

    def test_disabled_menu_skips_entries_but_still_reports_dependencies(self):
        lines = self.lines(menu_off=True, find=lambda module: None)
        self.assertIn("--apps", lines[0])
        self.assertFalse(any(line.startswith("[앱 메뉴") for line in lines))
        self.assertTrue(any("PySide6" in line for line in lines))

    def test_menu_disabled_reads_only_a_true_receipt_flag(self):
        receipt = self.home / "receipt.json"
        self.assertFalse(menu_report.menu_disabled(receipt))
        for value, expected in (({"menu_off": True}, True), ({"menu_off": "yes"}, False),
                                ({}, False), ([], False)):
            receipt.write_text(json.dumps(value))
            self.assertIs(menu_report.menu_disabled(receipt), expected)
        receipt.write_bytes(b"\xff")
        self.assertFalse(menu_report.menu_disabled(receipt))

    def test_report_covers_every_menu_app(self):
        self.assertEqual(set(self.entries), {app.desktop_id for app in available_apps(ROOT, menu=True)})


if __name__ == "__main__":
    unittest.main()
