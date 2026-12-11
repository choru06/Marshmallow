#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fixture contract checks run without importing PySide or loading Qt."""
import ast
import json
from pathlib import Path
import tempfile
import unittest

from sugar_evidence import EvidenceWarnings, render_scene, SHELL_MARKER, find_visual_item

HERE = Path(__file__).resolve().parent


class FakeWarning:
    def __init__(self, value):
        self.value = value

    def toString(self):
        return self.value


class EvidenceTests(unittest.TestCase):
    def test_literal_percent_and_encoded_path_are_preserved(self):
        with tempfile.TemporaryDirectory(prefix="space % qml ") as directory:
            template = ('import "' + SHELL_MARKER + '" as Shell\n'
                        'import "' + SHELL_MARKER + '/ThemeCatalog.js" as Catalog\n'
                        'function next(i) { return (i+1) % 7; }\n'
                        'Text { text: "80% / %s" }\n')
            result = render_scene(template, directory)
            uri = Path(directory).resolve().as_uri()
            self.assertEqual(result, template.replace(SHELL_MARKER, uri))
            self.assertIn("%25", uri)
            self.assertIn("%20", uri)
            self.assertIn("80% / %s", result)
            self.assertIn("% 7", result)

    def test_invalid_template_fails_before_qt_load(self):
        for template in ('import "%s" as Shell', 'no marker',
                         'import "' + SHELL_MARKER + '" as Shell\n import "%s/Other.js" as Other',
                         'import "' + SHELL_MARKER + '" as Shell\n theme: theme\n',
                         'import "' + SHELL_MARKER + '" as Shell\n center: center; '):
            with self.subTest(template=template), self.assertRaises(ValueError):
                render_scene(template, HERE)

    def test_all_existing_sugar_scenes_use_safe_imports(self):
        scripts = sorted(HERE.glob("render_sugar_*.py"))
        self.assertGreaterEqual(len(scripts), 6)
        for path in scripts:
            with self.subTest(path=path.name):
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                scenes = [node.value for node in tree.body
                          if isinstance(node, ast.Assign)
                          and any(isinstance(target, ast.Name) and target.id == "SCENE"
                                  for target in node.targets)]
                self.assertEqual(len(scenes), 1)
                source = ast.literal_eval(scenes[0])
                result = render_scene(source, HERE.parent / "companion-shell")
                self.assertNotIn(SHELL_MARKER, result)

    def test_visual_lookup_uses_visual_parentage_and_rejects_ambiguity(self):
        class Item:
            def __init__(self, name, *children):
                self.name, self.children = name, children

            def objectName(self):
                return self.name

            def childItems(self):
                return list(self.children)

        target = Item("delegate")
        root = Item("root", Item("content", Item("repeater", target)), Item("other"))
        self.assertIs(find_visual_item(root, "delegate"), target)
        self.assertIs(find_visual_item(root, "root"), root)
        for bad in (Item("root"), None, Item("root", target, Item("delegate"))):
            with self.assertRaises(RuntimeError):
                find_visual_item(bad, "delegate")

    def test_binding_failures_cannot_be_published_as_valid_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            warnings = EvidenceWarnings()
            warnings.collect([FakeWarning("font fallback information")])
            warnings.verify(directory, "ready")
            report = json.loads((Path(directory) / "qml-warnings.json").read_text())
            self.assertEqual(report["binding_errors"], [])
            failures = ["file.qml: TypeError: Cannot read property 'ink' of undefined",
                        "file.qml: ReferenceError: fixtureTheme is not defined",
                        "file.qml: Unable to assign [undefined] to bool",
                        "file.qml: Binding loop detected"]
            warnings.collect([FakeWarning(message) for message in failures])
            with self.assertRaises(RuntimeError):
                warnings.verify(directory, "captured")
            report = json.loads((Path(directory) / "qml-warnings.json").read_text())
            self.assertEqual(report["binding_errors"], failures)
            self.assertEqual(len(report["warnings"]), 5)


if __name__ == "__main__":
    unittest.main()
