#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""source/build_design.py manages only the weather files it generated."""
import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("build_design", ROOT / "source/build_design.py")
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)


class WeatherMirrorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="marshmallow-design-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "source").mkdir()
        shutil.copy2(ROOT / "source/design.json", self.root / "source/design.json")
        (self.root / "companion-shell").mkdir()
        self.mirror = self.root / "companion-shell/weather"
        for name, value in (("ROOT", self.root), ("WEATHER_MIRROR", self.mirror)):
            patcher = mock.patch.object(build, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_build(self, *args):
        with mock.patch("sys.argv", ["build_design.py", *args]):
            try:
                build.main()
            except SystemExit as exit:
                return exit.code
        return 0

    def test_extra_files_are_kept_and_do_not_fail_the_check(self):
        self.assertEqual(self.run_build(), 0)
        self.assertEqual(self.run_build("--check"), 0)
        extra = self.mirror / "qmldir"
        extra.write_text("module weather\n")
        (self.mirror / ".WeatherScene.qml.swp").write_bytes(b"\0swap")
        (self.mirror / "assets").mkdir()
        self.assertEqual(self.run_build("--check"), 0)
        self.assertEqual(self.run_build(), 0)
        self.assertEqual(extra.read_text(), "module weather\n")
        self.assertTrue((self.mirror / "assets").is_dir())

    def test_stale_generated_and_edited_files_are_still_caught(self):
        self.run_build()
        generated = sorted(p for p in self.mirror.iterdir() if p.suffix in (".qml", ".js"))
        self.assertTrue(generated)
        stale = self.mirror / "Removed.qml"
        stale.write_text("// " + build.MIRROR_NOTE + "\nItem {}\n")
        self.assertEqual(self.run_build("--check"), 1)
        self.run_build()
        self.assertFalse(stale.exists())
        generated[0].write_text(generated[0].read_text() + "// local edit\n")
        self.assertEqual(self.run_build("--check"), 1)
        generated[0].unlink()
        self.assertEqual(self.run_build("--check"), 1)


if __name__ == "__main__":
    unittest.main()
