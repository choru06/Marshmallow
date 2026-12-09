"""Qt-free tests for the shipped QML module adapter."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from apps.native.shared_js import module_source


class SharedJsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name, content):
        (self.root / name).write_text(content, encoding="utf-8")

    def test_directives_and_namespace(self):
        self.write("JsonValueEqual.js", '.pragma library\nfunction equal(a,b) { return a === b; }\n')
        self.write("ThemeCatalog.js", '.pragma library\n.import "JsonValueEqual.js" as JsonValueEqual\n'
                   'function resolvePalette(a,b) { return JsonValueEqual.equal(a,b); }\n'
                   'function effectiveMaterial() { return "jelly"; }\n'
                   'function surfaceTone() { return "#FFFFFF"; }\n'
                   'function paletteMode() { return "palette"; }\n')
        source = module_source(self.root, "ThemeCatalog.js")
        self.assertNotIn(".pragma library", source)
        self.assertNotIn('.import "', source)
        self.assertIn("const JsonValueEqual = (function()", source)
        if shutil.which("node"):
            script = 'const m = ' + source + '; console.log(JSON.stringify([m.resolvePalette(1,1), m.resolvePalette(1,2), m.effectiveMaterial(), typeof m.equal, typeof equal]));'
            result = subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout), [True, False, "jelly", "undefined", "undefined"])

    def test_reject_unlisted_modules_and_directives(self):
        for directive in ('.import "../secret.js" as Secret', '.import "arbitrary.js" as Secret',
                          '.import QtQuick 2.0 as QtQuick', '.pragma strict'):
            with self.subTest(directive=directive):
                self.write("ThemeCatalog.js", directive + "\n")
                with self.assertRaises(ValueError):
                    module_source(self.root, "ThemeCatalog.js")
        with self.assertRaises(ValueError):
            module_source(self.root, "../ThemeCatalog.js")

    def test_cycle_duplicate_namespace_and_missing_dependency(self):
        self.write("ThemeCatalog.js", '.import "JsonValueEqual.js" as Equal\n')
        with self.assertRaises(OSError):
            module_source(self.root, "ThemeCatalog.js")
        self.write("JsonValueEqual.js", '.import "ThemeCatalog.js" as Catalog\n')
        with self.assertRaisesRegex(ValueError, "cycle"):
            module_source(self.root, "ThemeCatalog.js")
        self.write("JsonValueEqual.js", 'function equal(a,b){return a===b;}\n')
        self.write("ThemeCatalog.js", '.import "JsonValueEqual.js" as Equal\n.import "JsonValueEqual.js" as Equal\n')
        with self.assertRaisesRegex(ValueError, "namespace"):
            module_source(self.root, "ThemeCatalog.js")

    def test_motion_export_is_isolated(self):
        self.write("motion.js", '.pragma library\nvar internal=2; function resolve(n){return n*internal;}\n')
        if shutil.which("node"):
            script = 'const m = ' + module_source(self.root, "motion.js") + '; console.log(JSON.stringify([m.resolve(3),typeof m.internal,typeof internal]));'
            result = subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout), [6, "undefined", "undefined"])


if __name__ == "__main__":
    unittest.main()
