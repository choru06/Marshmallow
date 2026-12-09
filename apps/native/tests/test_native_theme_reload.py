"""Qt-free identity checks for native appearance reloads."""
import tempfile
import unittest
from pathlib import Path

from apps.native.theme_reload import snapshot_key, prime_snapshot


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


class PrimeSnapshotTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in ("design.json", "palettes.json", "dark-palettes.json"):
            (self.root / name).write_text("{}")
        self.prefs = {"appearance_settings": {"fontChoice": "system"},
                      "motion_settings": {"animationsEnabled": True}}
        self.font = "System"

    def key(self, prefs=None, battery=False):
        return snapshot_key(self.prefs if prefs is None else prefs, battery, self.font, self.root)

    def build(self):
        return {"paletteSource": "shared", "motionAvailable": True,
                "pageMotionSettings": {"animationsEnabled": True, "reducedMotion": False}}

    def prime(self, build=None):
        return prime_snapshot(self.prefs, False, lambda: self.font, self.root, build or self.build)

    def test_defaults_and_reload_identity(self):
        theme, key = self.prime()
        self.assertEqual(theme, self.build())
        self.assertIsNotNone(key)
        self.assertEqual(key, self.key({**self.prefs, "flavour": "Strawberry", "dark": False,
                                       "radius": None, "reduced_motion": False}))
        self.assertNotEqual(key, self.key(battery=True))
        self.assertNotEqual(key, self.key({**self.prefs, "radius": 28}))

    def test_resource_or_font_change_during_build_disables_prime(self):
        def build():
            (self.root / "design.json").write_text('{"new":true}')
            return self.build()
        self.assertIsNone(self.prime(build)[1])
        def font():
            self.font = "Changed"
            return self.build()
        self.assertIsNone(self.prime(font)[1])

    def test_incomplete_or_missing_resource_never_primes(self):
        for key, value in (("paletteSource", "fallback"), ("paletteSource", None),
                           ("motionAvailable", False), ("pageMotionSettings", {})):
            self.assertIsNone(self.prime(lambda: {**self.build(), key: value})[1])
        (self.root / "palettes.json").unlink()
        self.assertIsNone(self.prime()[1])

    def test_changed_live_inputs_cannot_match_prime(self):
        key = self.prime()[1]
        self.assertIsNotNone(key)
        for patch in ({"dark": True}, {"flavour": "Mint"},
                      {"motion_settings": {"animationsEnabled": False}},
                      {"appearance_settings": {"fontChoice": "rounded"}}, {"reduced_motion": True}):
            self.assertNotEqual(key, self.key({**self.prefs, **patch}))
        (self.root / "palettes.json").write_text('{"changed":true}')
        self.assertNotEqual(key, self.key())


if __name__ == "__main__":
    unittest.main()
