#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The companion weather source is canonical; only generated copies are managed."""
import contextlib
import importlib.util
import io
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
        self.source = self.root / "companion-shell/weather"
        self.source.mkdir(parents=True)
        self.mirror = self.root / "data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather"
        self.mirror.parent.mkdir(parents=True)
        self.scene = self.source / "WeatherScene.qml"
        self.scene.write_text("// SPDX-License-Identifier: MIT\npragma ComponentBehavior: Bound\nimport QtQuick\nItem {}\n")
        self.logic = self.source / "WeatherLogic.js"
        self.logic.write_text(".pragma library\n\nvar value = 1;\n")
        self.original_source = build.WEATHER_SOURCE
        self.original_mirror = build.WEATHER_MIRROR
        for name, value in (("ROOT", self.root), ("WEATHER_SOURCE", self.source), ("WEATHER_MIRROR", self.mirror)):
            patcher = mock.patch.object(build, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_build(self, *args):
        with mock.patch("sys.argv", ["build_design.py", *args]), contextlib.redirect_stderr(io.StringIO()):
            try:
                build.main()
            except SystemExit as exit:
                return exit.code
        return 0

    def test_companion_is_canonical_and_only_plasma_is_generated(self):
        self.assertEqual(self.original_source, ROOT / "companion-shell/weather")
        self.assertEqual(self.original_mirror, ROOT / "data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather")
        original = {p.name: p.read_text() for p in self.source.iterdir()}
        self.assertEqual(self.run_build(), 0)
        self.assertEqual(self.run_build("--check"), 0)
        note = "// " + build.MIRROR_NOTE + "\n"
        for name, text in original.items():
            self.assertEqual((self.source / name).read_text(), text)
            mirrored = (self.mirror / name).read_text()
            self.assertEqual(mirrored.count(note), 1)
            self.assertEqual(mirrored.replace(note, ""), text)
        self.assertTrue((self.mirror / self.logic.name).read_text().startswith(".pragma library\n"))
        self.logic.write_text(original[self.logic.name] + "var other = 2;\n")
        self.assertEqual(self.run_build("--check"), 1)
        self.assertEqual(self.run_build(), 0)
        self.assertEqual(self.run_build("--check"), 0)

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
        self.assertEqual(self.run_build(), 0)
        generated = sorted(p for p in self.mirror.iterdir() if p.suffix in (".qml", ".js"))
        stale = self.mirror / "Removed.qml"
        stale.write_text("// " + build.MIRROR_NOTE + "\nItem {}\n")
        self.assertEqual(self.run_build("--check"), 1)
        self.assertEqual(self.run_build(), 0)
        self.assertFalse(stale.exists())
        generated[0].write_text(generated[0].read_text() + "// local edit\n")
        self.assertEqual(self.run_build("--check"), 1)
        self.assertEqual(self.run_build(), 0)
        generated[0].unlink()
        self.assertEqual(self.run_build("--check"), 1)

    def test_unmanaged_destination_collision_is_not_overwritten(self):
        self.mirror.mkdir()
        target = self.mirror / self.scene.name
        target.write_text("// user-owned file\n")
        self.assertEqual(self.run_build(), 1)
        self.assertEqual(target.read_text(), "// user-owned file\n")
        self.assertFalse((self.mirror / self.logic.name).exists())

    def test_symlink_destination_is_never_followed(self):
        self.mirror.mkdir()
        target = self.mirror / self.scene.name
        external = self.root / "external.qml"
        external.write_text("// keep me\n")
        target.symlink_to(external)
        self.assertEqual(self.run_build(), 1)
        self.assertTrue(target.is_symlink())
        self.assertEqual(external.read_text(), "// keep me\n")

    def test_empty_source_does_not_delete_existing_generated_files(self):
        self.assertEqual(self.run_build(), 0)
        before = {p.name: p.read_bytes() for p in self.mirror.iterdir()}
        self.scene.unlink()
        self.logic.unlink()
        self.assertEqual(self.run_build(), 1)
        self.assertEqual({p.name: p.read_bytes() for p in self.mirror.iterdir()}, before)


if __name__ == "__main__":
    unittest.main()
