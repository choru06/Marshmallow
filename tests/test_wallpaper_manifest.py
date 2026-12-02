"""Check native wallpaper registration and KConfig/UI persistence contracts."""
import json
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "data/plasma/wallpapers/org.marshmallow.lockscreen"
UI = PLUGIN / "contents/ui"


class WallpaperManifest(unittest.TestCase):
    def test_existing_plugin_remains_registered_and_self_contained(self):
        manifest = json.loads((PLUGIN / "metadata.json").read_text())
        self.assertEqual(manifest["KPackageStructure"], "Plasma/Wallpaper")
        self.assertEqual(manifest["KPlugin"]["Id"], "org.marshmallow.lockscreen")
        for name in ("main.qml", "config.qml", "WallpaperView.qml", "WallpaperSettings.qml",
                     "weather/WeatherScene.qml", "weather/WeatherProvider.qml", "weather/WeatherLogic.js",
                     "weather/AnimatedWallpaper.qml", "weather/VideoWallpaper.qml", "weather/WallpaperMedia.js"):
            self.assertTrue((UI / name).is_file(), name)
        # Each local import/resolve used by the shared files must survive being
        # installed as a standalone Plasma package, without the companion tree.
        for name in ("WallpaperView.qml", "WallpaperSettings.qml", "weather/AnimatedWallpaper.qml", "weather/VideoWallpaper.qml"):
            path = UI / name
            for relative in re.findall(r'^import "([^"\n]+)"', path.read_text(), re.MULTILINE):
                self.assertTrue((path.parent / relative).exists(), f"{name}: {relative}")

    def test_every_native_setting_has_matching_kconfig_type_and_default(self):
        entries = ET.parse(PLUGIN / "contents/config/main.xml").getroot().findall(".//{*}entry")
        schema = {entry.attrib["name"]: (entry.attrib["type"], entry.find("{*}default").text or "") for entry in entries}
        qml = (UI / "WallpaperSettings.qml").read_text()
        settings = re.findall(r'property (string|bool|real) cfg_(\w+): (.+)', qml)
        values = {name: (kind, literal.strip()) for kind, name, literal in settings if not name.endswith("Default")}
        defaults = {name[:-7]: (kind, literal.strip()) for kind, name, literal in settings if name.endswith("Default")}
        self.assertEqual(set(values), set(schema))
        self.assertEqual(defaults, values)
        types = {"String": "string", "Bool": "bool", "Double": "real"}
        for name, (kind, text) in schema.items():
            with self.subTest(name=name):
                self.assertEqual(values[name][0], types[kind])
                expected = json.loads(values[name][1])
                actual = text if kind == "String" else text == "true" if kind == "Bool" else float(text)
                self.assertEqual(actual, expected)
        self.assertEqual(schema["Mode"], ("String", "artwork"))
        self.assertEqual(schema["WeatherEnabled"], ("Bool", "false"))
        self.assertEqual(schema["LocationName"], ("String", ""))
        self.assertEqual(schema["AnimationSource"], ("String", ""))
        self.assertEqual(schema["ProtectClock"], ("Bool", "true"))
        # A value used by the live view must actually be saved by KConfig.
        read_keys = set(re.findall(r'option\("(\w+)"', (UI / "WallpaperView.qml").read_text()))
        self.assertLessEqual(read_keys, set(schema))

    def test_native_weather_palette_matches_the_authoritative_palette(self):
        palettes = json.loads((ROOT / "source/palettes.json").read_text())
        entries = re.findall(r'\{ id: "([^"]+)"([^\n]+)\}', (UI / "Palettes.js").read_text())
        self.assertEqual({name for name, _ in entries}, set(palettes))
        for name, fields in entries:
            values = dict(re.findall(r'(\w+): "([^"]+)"', fields))
            for key in ("ink", "accent", "view", "card", "tint"):
                self.assertEqual(values[key], palettes[name][key], f"{name}.{key}")
            self.assertEqual(values["secondary"], palettes[name]["muted"])


if __name__ == "__main__":
    unittest.main()
