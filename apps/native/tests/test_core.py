import unittest
import tempfile
import json
from pathlib import Path
from apps.native.core import calculate, theme_snapshot, FLAVOURS, contrast, shell_preferences, shader_pack_ready, material_opacity, on_battery, effective_graphics_quality, accessible_palette


class CalculatorTests(unittest.TestCase):
    def test_core_defers_calculator_and_shader_dependencies(self):
        import subprocess
        import sys

        # A fresh interpreter avoids other tests' eager calculator/hash imports.
        # Preload the common stdlib imports so the test concerns our module.
        script = """
import sys
from functools import lru_cache
import json
import os
from datetime import datetime
from pathlib import Path
import re
sys.path.insert(0, sys.argv[1])
optional = {"decimal", "hashlib", "unicodedata"}
before = set(sys.modules)
from apps.native import core
assert not (optional & (set(sys.modules) - before)), sorted(optional & (set(sys.modules) - before))
assert not core.calculate(None)["ok"]
assert not (optional & (set(sys.modules) - before))
assert core.calculate("−２×３") == {"ok": True, "text": "-6", "error": ""}
assert "decimal" in sys.modules and "unicodedata" in sys.modules
assert "hashlib" not in sys.modules or "hashlib" in before
assert not core.shader_pack_ready(Path(sys.argv[2]) / "missing")
assert "hashlib" in sys.modules
"""
        root = Path(__file__).resolve().parents[3]
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", script,
                                     str(root), directory], capture_output=True,
                                    text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


    def test_arithmetic(self):
        for expression, expected in [
            ("1+2*3", "7"), ("(1+2)*3", "9"), ("0.1+0.2", "0.3"),
            ("−２×３", "-6"), ("3/-2", "-1.5"), ("2--3", "5"),
            ("2026-12-03", "2011"), ("  4  /  2  ", "2"), ("1e3+1", "1001"),
            ("-0", "0"), ("0.0000001", "1E-7"), ("1e30", "1E+30"),
        ]:
            with self.subTest(expression=expression):
                self.assertEqual(calculate(expression), dict(ok=True, text=expected, error=""))

    def test_rejects_unsafe_or_invalid(self):
        for expression in ["", " ", "1/0", "0/0", "1+", "()", "(2", "2 3", "2(3)",
                           "1; import os", "__import__('os')", "Infinity", "NaN", "2**3",
                           "1e999", "1e-999", "1e120*10", "1e-120/10", "1e120*1e120/1e120",
                           "(" * 25 + "1" + ")" * 25, "-" * 25 + "1", "1" * 129, None]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertFalse(result["ok"])
                self.assertEqual(result["text"], "")
                self.assertTrue(result["error"])

    def test_result_can_be_reused(self):
        for expression in ["1/3", "1e30", "1e-30", "-0.001"]:
            first = calculate(expression)
            self.assertTrue(first["ok"])
            self.assertEqual(calculate(first["text"]), first)


    def test_grouped_number_literals(self):
        for expression, expected in [
            ("1,920 × 1,080", "2073600"), ("1,234.5 + 0.5", "1235"),
            ("−１，０００÷２", "-500"), ("(2,000+500)%", "25"),
            ("1,234e-2", "12.34"), ("12,345,678", "12345678"),
            ("1,000.", "1000"), (".5+1,000", "1000.5"),
        ]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertEqual(result, dict(ok=True, text=expected, error=""))
                self.assertEqual(calculate(result["text"]), result)

    def test_invalid_grouping_is_never_silently_removed(self):
        for expression in ["1,2", "12,34", "1,2345", "1234,567",
                           "1,,000", ",123", "1,", "1, 000", "1 ,000",
                           "1.2,345", "1e1,000", "1,000,00", "1,000 2",
                           "1,000(2)", "1,000; import os", "1,000/0",
                           "1,000e120", "1,000%%", "1,000" + " " * 124]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertFalse(result["ok"])
                self.assertEqual(result["text"], "")
                self.assertTrue(result["error"])

    def test_percent_postfix(self):
        for expression, expected in [
            ("10%", "0.1"), ("200×10%", "20"), ("200×(1-15%)", "170"),
            ("200+10%", "200.1"), ("(20+5)%", "0.25"), ("-25%", "-0.25"),
            ("50%+25%", "0.75"), ("1/50%", "2"), ("２５％", "0.25"),
            ("1e2%", "1"), ("0%", "0"), ("100%×100%", "1"),
            ("1e-118%", "1E-120"), ("1e120%", "1E+118"),
        ]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertEqual(result, dict(ok=True, text=expected, error=""))
                self.assertEqual(calculate(result["text"]), result)

    def test_percent_rejects_invalid_and_out_of_range(self):
        for expression in ["%", "%10", "10%%", "10%2", "10%(2)", "1+%", "1/0%",
                           "1e-119%", "1e121%", "(1e120*10)%", "10%" + " " * 126]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertFalse(result["ok"])
                self.assertEqual(result["text"], "")
                self.assertTrue(result["error"])
        self.assertEqual(calculate("1/0%")['error'], "0으로 나눌 수 없습니다.")
        self.assertEqual(calculate("1e-119%")['error'], "계산 범위를 벗어났습니다.")


def reference_luminance(color):
    # The original sRGB formula, evaluated directly rather than through a table.
    channels = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
    linear = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels]
    return sum(x * w for x, w in zip(linear, (0.2126, 0.7152, 0.0722)))


class ThemeTests(unittest.TestCase):
    def test_luminance_matches_direct_formula_exactly(self):
        import random
        from apps.native.core import luminance
        for value in range(256):
            for color in (f"#{value:02x}0000", f"#00{value:02x}00", f"#0000{value:02x}",
                          "#" + f"{value:02X}" * 3):
                self.assertEqual(luminance(color), reference_luminance(color))
        rng = random.Random(42)
        for _ in range(10000):
            color = f"#{rng.randrange(1 << 24):06x}"
            self.assertEqual(luminance(color), reference_luminance(color))
        for color in (None, [], {}, "#123", "#1234567", "red", "#ABCDEF\n", "#zzzzzz"):
            with self.assertRaises(ValueError):
                luminance(color)

    def test_palette_and_material_match_direct_formula(self):
        import random
        from unittest.mock import patch
        from apps.native import core
        rng = random.Random(42)
        roles = ("window", "view", "card", "controlSurface", "tint", "ink",
                 "muted", "accent", "pressed", "pressedStrong")
        for _ in range(16):
            palette = {role: f"#{rng.randrange(1 << 24):06x}" for role in roles}
            for dark in (False, True):
                for minimum in (4.5, 7):
                    def resolve():
                        colors = accessible_palette(palette, dark, minimum)
                        opacity = [material_opacity(colors[role], (colors["ink"], colors["muted"]))
                                   for role in ("window", "card", "controlSurface")]
                        return colors, opacity
                    with patch.object(core, "luminance", reference_luminance):
                        expected = resolve()
                    self.assertEqual(resolve(), expected)

    def test_shell_preferences_are_read_only_and_whitelisted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            data = dict(schemaVersion=5, flavour="Mint", appearanceMode="evening",
                        nightStartHour=19, nightEndHour=7, surfaceRoundness=28,
                        reducedMotion=True, motionDessert="jelly", speed=1.5,
                        motionOverrides={"stretch": 1.5, "unknown": {"secret": "private"}},
                        memo="private", weatherLatitude=1, colorMode="custom", customAccent="#00FF00",
                        material="glass", surfaceMaterials={"widget": "jelly", "unknown": "private"},
                        highContrast=True, reduceTransparency=True, textScale=1.2)
            raw = json.dumps(data)
            path.write_text(raw)
            prefs = shell_preferences(path, hour=22)
            self.assertEqual(prefs["flavour"], "Mint")
            self.assertTrue(prefs["dark"])
            self.assertTrue(prefs["reduced_motion"])
            self.assertEqual(prefs["radius"], 28)
            self.assertEqual(prefs["motion_settings"]["motionOverrides"], {"stretch": 1.5})
            self.assertNotIn("private", json.dumps(prefs))
            self.assertEqual(prefs["appearance_settings"]["surfaceMaterials"], {"widget": "jelly"})
            self.assertEqual(prefs["appearance_settings"]["customAccent"], "#00FF00")
            self.assertTrue(prefs["appearance_settings"]["highContrast"])
            self.assertEqual(path.read_text(), raw)
            self.assertFalse(shell_preferences(path, hour=12)["dark"])
            path.write_text('{"schemaVersion": 999}')
            self.assertEqual(shell_preferences(path), {})
            self.assertIsNone(shell_preferences(path, strict=True))
            path.write_text('{"speed": NaN}')
            self.assertEqual(shell_preferences(path), {})

    def test_shell_font_press_and_power_contract(self):
        self.assertEqual(effective_graphics_quality("detail", True, True), "simple")
        self.assertEqual(effective_graphics_quality("detail", False, True), "detail")
        self.assertEqual(effective_graphics_quality("detail", True, False), "detail")
        self.assertEqual(effective_graphics_quality("invalid", False, True), "balanced")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(json.dumps(dict(useSystemFont=False, pressResponse="tilt",
                pressColorMode="auto", graphicsOnBattery=True)), encoding="utf-8")
            prefs = shell_preferences(path, system_dark=True)
            self.assertTrue(prefs["dark"])
            appearance = prefs["appearance_settings"]
            self.assertEqual(appearance["fontChoice"], "suit")
            self.assertEqual(appearance["pressResponse"], "tilt")
            self.assertEqual(appearance["pressColorMode"], "auto")
            self.assertTrue(appearance["graphicsOnBattery"])
            path.write_text(json.dumps(dict(fontChoice="rounded", useSystemFont=True)), encoding="utf-8")
            self.assertEqual(shell_preferences(path)["appearance_settings"]["fontChoice"], "rounded")

    def test_shader_digest_and_material_contrast_policy(self):
        import hashlib
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "surface-glass.frag"
            binary = root / "surface-glass.frag.qsb"
            stamp = root / "surface-glass.frag.qsb.stamp"
            source.write_bytes(b"source")
            binary.write_bytes(b"binary")
            self.assertFalse(shader_pack_ready(root))
            stamp.write_text(hashlib.sha256(b"source").hexdigest() + "  -\n"
                             + hashlib.sha256(b"binary").hexdigest() + "  -\n")
            self.assertTrue(shader_pack_ready(root))
            binary.write_bytes(b"changed")
            self.assertFalse(shader_pack_ready(root))
            battery = root / "BAT0"
            battery.mkdir()
            (battery / "type").write_text("Battery")
            (battery / "status").write_text("Discharging")
            self.assertTrue(on_battery(root))
        for flavour in FLAVOURS:
            for dark in (False, True):
                t = theme_snapshot(flavour, dark)
                for role in ("window", "card"):
                    value = material_opacity(t[role], (t["ink"], t["muted"]))
                    self.assertGreaterEqual(value, 0)
                    self.assertLessEqual(value, 0.30)
                    for pole in (0, 255):
                        painted = "#" + "".join(f"{round(int(t[role][i:i+2],16)*(1-value)+pole*value):02x}"
                                                for i in (1,3,5))
                        if value:
                            self.assertGreaterEqual(contrast(t["ink"], painted), 4.5)
                            self.assertGreaterEqual(contrast(t["muted"], painted), 4.5)

    def test_material_bounds_reuse_identical_surface_colors(self):
        from unittest.mock import patch
        from apps.native import core

        inks = ("#33252B", "#765963")
        for surfaces in (("#F9EEF1", "#FFFFFF", "#FFFFFF"),
                         ("#FFFFFF", "#FFFFFF", "#FFFFFF"),
                         ("#F9EEF1", "#FFFFFF", "#F5CEDB")):
            expected = tuple(core.material_opacity(surface, inks) for surface in surfaces)
            with patch.object(core, "material_opacity", wraps=core.material_opacity) as bound:
                self.assertEqual(core.material_opacities(surfaces, inks), expected)
                self.assertEqual(bound.call_count, len(set(surfaces)))

    def test_material_opacity_matches_original_rgb_rounding_and_contrast(self):
        import random

        def reference(surface, inks, limit):
            channels = [int(surface[i:i+2], 16) for i in (1, 3, 5)]
            for step in range(round(limit * 100), -1, -1):
                alpha = step / 100
                grounds = ["#" + "".join(f"{round(c * (1-alpha) + pole * alpha):02x}" for c in channels)
                           for pole in (0, 255)]
                if all(contrast(ink, ground) >= 4.5 for ink in inks for ground in grounds):
                    return alpha
            return 0.0

        rng = random.Random(42)

        def color():
            return f"#{rng.randrange(0x1000000):06x}"

        for _ in range(2048):
            surface, inks = color(), (color(), color())
            limit = rng.choice([0, .01, .1, .3, .6, 1])
            self.assertEqual(material_opacity(surface, inks, limit),
                             reference(surface, inks, limit), (surface, inks, limit))
        for surface in ("#000000", "#FFFFFF", "#777777", "#-10000"):
            for limit in (-.1, 0, .3, 1, 1.01):
                # The original accepts empty inks and does not parse grounds
                # in that case, even outside the normal opacity domain.
                self.assertEqual(material_opacity(surface, (), limit),
                                 reference(surface, (), limit))
        with self.assertRaises(ValueError):
            material_opacity("#FFFFFF", ([],))
        self.assertEqual(material_opacity("#FFFFFF", ("#000000", "#000000"), .3), .3)

    def test_accessible_palette_repairs_mixed_tones_without_losing_high_contrast(self):
        backgrounds = ("window", "view", "card", "controlSurface", "tint")
        for flavour in FLAVOURS:
            for dark in (False, True):
                base = theme_snapshot(flavour, dark)
                base.update(controlSurface=base["card"], pressed=base["tint"], pressedStrong=base["accent"])
                for minimum in (4.5, 7):
                    for seed in ("#000000", "#FFFFFF", "#777777", "#FF0000", "#00FF00", "#0000FF"):
                        mixed = dict(base, window=seed, card="#777777", accent=seed,
                                     pressed="#777777", pressedStrong="#888888")
                        original = dict(mixed)
                        repaired = accessible_palette(mixed, dark, minimum)
                        self.assertEqual(mixed, original)
                        for foreground in ("ink", "muted", "accent"):
                            for bg in backgrounds:
                                self.assertGreaterEqual(contrast(repaired[foreground], repaired[bg]), minimum)
                        for fg, bg in (("onAccent", "accent"), ("onPressed", "pressed"),
                                       ("onPressedStrong", "pressedStrong")):
                            self.assertGreaterEqual(contrast(repaired[fg], repaired[bg]), minimum)
                        self.assertEqual(accessible_palette(repaired, dark, minimum), repaired)

    def test_accessible_palette_randomized_regression(self):
        import random
        rng = random.Random(51)
        backgrounds = ("window", "view", "card", "controlSurface", "tint")
        roles = backgrounds + ("accent", "ink", "muted", "pressed", "pressedStrong")
        for dark in (False, True):
            for minimum in (4.5, 7):
                for _ in range(64):
                    original = {key: f"#{rng.randrange(16777216):06X}" for key in roles}
                    repaired = accessible_palette(original, dark, minimum)
                    self.assertEqual(accessible_palette(repaired, dark, minimum), repaired)
                    for foreground in ("ink", "muted", "accent"):
                        for background in backgrounds:
                            self.assertGreaterEqual(contrast(repaired[foreground], repaired[background]), minimum)
                    for fg, bg in (("onAccent", "accent"), ("onPressed", "pressed"),
                                   ("onPressedStrong", "pressedStrong")):
                        self.assertGreaterEqual(contrast(repaired[fg], repaired[bg]), minimum)

    def test_accessible_palette_matches_first_linear_repair_step(self):
        import random

        backgrounds = ("window", "view", "card", "controlSurface", "tint")
        roles = backgrounds + ("accent", "ink", "muted", "pressed", "pressedStrong")

        def reference(colors, dark, minimum):
            result = dict(colors)
            white, black = "#FFFFFF", "#000000"
            paper, ink = (black, white) if dark else (white, black)

            def best_text(background):
                return max((white, black), key=lambda c: contrast(c, background))

            def toward(color, pole, acceptable):
                if acceptable(color):
                    return color
                start = [int(color[i:i+2], 16) for i in (1, 3, 5)]
                end = 255 if pole == white else 0
                for step in range(1, 101):
                    candidate = "#" + "".join(f"{round(v + (end-v)*step/100):02X}" for v in start)
                    if acceptable(candidate):
                        return candidate
                raise ValueError("No accessible tone")

            for role in backgrounds:
                result[role] = toward(result[role], paper, lambda c: contrast(c, ink) >= minimum)
            for role in ("ink", "muted", "accent"):
                result[role] = toward(result[role], ink, lambda c: all(
                    contrast(c, result[bg]) >= minimum for bg in backgrounds))
            result["onAccent"] = best_text(result["accent"])
            for color, foreground, preferred in (("pressed", "onPressed", "ink"),
                                                  ("pressedStrong", "onPressedStrong", "onAccent")):
                result[color] = toward(result[color], paper if color == "pressed" else ink,
                                       lambda c: contrast(best_text(c), c) >= minimum)
                result[foreground] = (result[preferred] if contrast(result[preferred], result[color]) >= minimum
                                      else best_text(result[color]))
            return result

        rng = random.Random(362)
        for dark in (False, True):
            for minimum in (4.5, 7, 3, 4.51):
                cases = [{key: f"#{rng.randrange(16777216):06X}" for key in roles}
                         for _ in range(64)]
                cases += [{key: "#" + f"{(value if i % 2 else 255-value):02X}" * 3
                           for i, key in enumerate(roles)} for value in range(0, 256, 5)]
                for original in cases:
                    self.assertEqual(accessible_palette(original, dark, minimum),
                                     reference(original, dark, minimum),
                                     (original, dark, minimum))

    def test_all_palettes(self):
        for flavour in FLAVOURS:
            for dark in (False, True):
                theme = theme_snapshot(flavour, dark)
                self.assertEqual(theme["version"], 1)
                self.assertEqual(theme["target"], 48)
                self.assertEqual(theme["radius"], 16)
                self.assertGreaterEqual(contrast(theme["onAccent"], theme["accent"]), 4.5)
                for surface in ("window", "view", "card", "tint"):
                    self.assertGreaterEqual(contrast(theme["ink"], theme[surface]), 4.5)

    def test_options_and_validation(self):
        for radius in (8, 16, 40):
            self.assertEqual(theme_snapshot(radius=radius, reduced_motion=True)["radius"], radius)
        for options in ({"radius": True}, {"radius": 41}, {"radius": 7}, {"radius": 8.5},
                        {"flavour": "unknown"}, {"dark": "true"}, {"reduced_motion": 1}):
            with self.assertRaises(ValueError):
                theme_snapshot(**options)


if __name__ == "__main__":
    unittest.main()
