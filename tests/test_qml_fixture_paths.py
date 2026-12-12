#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Copied Quickshell imports must preserve the repository asset root."""
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch

import qml_fixtures
import shell_components


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ("rounded/NanumSquareRoundR.ttf", "rounded/NanumSquareRoundB.ttf", "SUIT-Variable.ttf")


class FixturePathTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / 'checkout with % and "quotes"'
        self.work = Path(folder.name) / "separate runner"
        self.work.mkdir()
        self.qml = self.root / "tests/qml"
        self.shell = self.root / "companion-shell"
        self.shell.mkdir(parents=True)
        for name in ("stubs", "settings-stubs"):
            target = self.qml / name / "Quickshell"
            target.mkdir(parents=True)
            shutil.copy2(ROOT / "tests/qml" / name / "Quickshell/Quickshell.qml", target)
        io = self.qml / "settings-stubs/Quickshell/Io"
        io.mkdir()
        (io / "FileView.qml").write_text("function text() { return persistedText; }\n")
        (self.qml / "dock-imports").mkdir()
        shutil.copy2(ROOT / "tests/qml/dock-imports/Scope.qml", self.qml / "dock-imports")
        self.suite = self.qml / "tst_dock.qml"
        self.suite.write_text("import QtQuick\n")
        (self.root / "source").mkdir()
        for name in ("palettes.json", "dark-palettes.json"):
            (self.root / "source" / name).write_text("{}")
        # Presence markers for path resolution, not test fonts or Qt validation.
        for name in ASSETS:
            asset = self.root / "typography" / name
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.touch()

    def check_shell_path(self, imports, original):
        source = (imports / "Quickshell/Quickshell.qml").read_text()
        match = re.search(r'^\s*return ("(?:[^"\\]|\\.)*") \+ path;$', source, re.M)
        self.assertIsNotNone(match, "copied import must not resolve relative to itself")
        prefix = json.loads(match.group(1))
        self.assertEqual(prefix, str(self.shell) + "/")
        for name in ASSETS:
            self.assertTrue(Path(prefix + "../typography/" + name).is_file(), name)
        # Only the shellPath body may change; preserve the particular stub's API.
        body = r'(function shellPath\(path\) \{\n)[^\n]+'
        self.assertEqual(re.sub(body, r'\1<path>', source), re.sub(body, r'\1<path>', original))

    def dock_imports(self):
        with patch.multiple(shell_components, ROOT=self.root, SHELL=self.shell, QML_TESTS=self.qml):
            destination, imports = shell_components.prepare_component(self.suite, self.work)
        self.assertEqual(destination, self.work / self.suite.name)
        return imports

    def test_dock_copy_rebases_default_stub_and_preserves_scope(self):
        stub = self.qml / "stubs/Quickshell/Quickshell.qml"
        original = stub.read_text()
        imports = self.dock_imports()
        self.check_shell_path(imports, original)
        self.assertEqual(stub.read_text(), original)
        self.assertEqual((imports / "Quickshell/Scope.qml").read_bytes(),
                         (self.qml / "dock-imports/Scope.qml").read_bytes())

    def test_settings_overlay_keeps_its_own_stub_and_palette(self):
        stub = self.qml / "settings-stubs/Quickshell/Quickshell.qml"
        original = stub.read_text()
        with patch.object(qml_fixtures, "ROOT", self.root):
            imports = qml_fixtures.prepare_imports(self.work / "imports")
        self.check_shell_path(imports, original)
        self.assertEqual(stub.read_text(), original)
        self.assertIn('path.endsWith("/source/dark-palettes.json")',
                      (imports / "Quickshell/Io/FileView.qml").read_text())

    def test_dock_rejects_an_unrecognized_stub_body(self):
        stub = self.qml / "stubs/Quickshell/Quickshell.qml"
        stub.write_text(stub.read_text().replace("return decodeURIComponent", "return String"))
        with self.assertRaisesRegex(RuntimeError, "fixture shellPath changed"):
            self.dock_imports()


if __name__ == "__main__":
    unittest.main()
