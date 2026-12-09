"""Qt-free identity checks for native appearance reloads."""
import tempfile
import unittest
from pathlib import Path

from apps.native.theme_reload import snapshot_key
from apps.native.core import normalize_surface_optics


class ThemeReloadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name)
        for name in ("design.json", "palettes.json", "dark-palettes.json"):
            (self.source / name).write_text("{}", encoding="utf-8")
        self.prefs = {"dark": False, "appearance_settings": {"material": "jelly", "highContrast": True}}

    def key(self, prefs=None, battery=False, font="System"):
        return snapshot_key(self.prefs if prefs is None else prefs, battery, font, self.source)

    def test_semantic_order_and_mutation(self):
        first = self.key()
        self.assertEqual(first, self.key({"appearance_settings": {"highContrast": True, "material": "jelly"}, "dark": False}))
        self.prefs["appearance_settings"]["material"] = "paper"
        self.assertNotEqual(first, self.key())

    def test_battery_font_dark_and_resources_are_independent_inputs(self):
        first = self.key()
        self.assertNotEqual(first, self.key(battery=True))
        self.assertNotEqual(first, self.key(font="Other"))
        self.assertNotEqual(first, self.key({**self.prefs, "dark": True}))
        (self.source / "dark-palettes.json").write_text("{\"other\":1}", encoding="utf-8")
        self.assertEqual(first, self.key(), "inactive palette does not affect the current theme")
        replacement = self.source / "new.json"
        replacement.write_text("{\"other\":2}", encoding="utf-8")
        replacement.replace(self.source / "palettes.json")
        second = self.key()
        self.assertNotEqual(first, second)
        (self.source / "design.json").write_text("{\"radius\":2}", encoding="utf-8")
        self.assertNotEqual(second, self.key())

    def test_optics_channels_are_bounded_and_invalidate_theme_identity(self):
        data = {"panel": {"glossStrength": 0, "textureStrength": 90.5},
                "dock": {"glossStrength": True, "textureStrength": float("inf")},
                "widget": {"glossStrength": 200, "textureStrength": -7},
                "unknown": {"glossStrength": 100}}
        values = normalize_surface_optics(data)
        self.assertEqual(values, {
            "panel": {"glossStrength": 0, "textureStrength": 91},
            "dock": {"glossStrength": -1, "textureStrength": -1},
            "widget": {"glossStrength": 100, "textureStrength": -1},
            "control": {"glossStrength": -1, "textureStrength": -1}})
        first = self.key()
        self.prefs["appearance_settings"]["surfaceOptics"] = values
        second = self.key()
        self.assertNotEqual(first, second)
        values["control"]["textureStrength"] = 0
        self.assertNotEqual(second, self.key())

    def test_invalid_input_and_missing_resource_disable_cache(self):
        self.assertIsNone(self.key({"bad": float("nan")}))
        self.assertIsNone(self.key({"bad": object()}))
        (self.source / "palettes.json").unlink()
        self.assertIsNone(self.key())


if __name__ == "__main__":
    unittest.main()
