"""Qt-free identity checks for native appearance reloads."""
import tempfile
import unittest
from pathlib import Path

from apps.native.theme_reload import snapshot_key, effective_preferences, initial_snapshot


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

    def test_invalid_input_and_missing_resource_disable_cache(self):
        self.assertIsNone(self.key({"bad": float("nan")}))
        self.assertIsNone(self.key({"bad": object()}))
        (self.source / "palettes.json").unlink()
        self.assertIsNone(self.key())


class InitialSnapshotTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name)
        for name in ('design.json', 'palettes.json', 'dark-palettes.json'):
            (self.source / name).write_text('{}', encoding='utf-8')
        self.prefs = effective_preferences(appearance_settings={'fontChoice': 'system'})
        self.theme = dict(paletteSource='shared', motionAvailable=True,
                          pageMotionSettings={'reducedMotion': False})
        self.font = 'System'

    def seed(self, build=None):
        return initial_snapshot(self.prefs, False, lambda: self.font, self.source,
                                build or (lambda: self.theme))

    def test_equal_effective_inputs_match_and_changed_inputs_do_not(self):
        theme, key = self.seed()
        self.assertIs(theme, self.theme)
        self.assertIsNotNone(key)
        self.assertEqual(key, snapshot_key(effective_preferences(**{'appearance_settings': {'fontChoice': 'system'}}),
                                           False, self.font, self.source))
        for other, battery, font in [(dict(self.prefs, dark=True), False, self.font),
                                     (self.prefs, True, self.font), (self.prefs, False, 'Other'),
                                     (dict(self.prefs, radius=20), False, self.font)]:
            self.assertNotEqual(key, snapshot_key(other, battery, font, self.source))

    def test_resource_and_font_changes_during_build_do_not_seed(self):
        def replace():
            (self.source / 'design.json').write_text('{"changed":true}', encoding='utf-8')
            return self.theme
        self.assertIsNone(self.seed(replace)[1])
        def font_change():
            self.font = 'Other'
            return self.theme
        self.assertIsNone(self.seed(font_change)[1])
        (self.source / 'palettes.json').unlink()
        self.assertIsNone(self.seed()[1])

    def test_fallback_or_incomplete_resolution_is_retried(self):
        for patch in [dict(paletteSource='fallback'), dict(motionAvailable=False),
                      dict(pageMotionSettings={'animationsEnabled': False})]:
            self.assertIsNone(self.seed(lambda: dict(self.theme, **patch))[1])


if __name__ == "__main__":
    unittest.main()
