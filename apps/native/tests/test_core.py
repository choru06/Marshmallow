import unittest
import tempfile
import json
from pathlib import Path
from apps.native.core import calculate, theme_snapshot, FLAVOURS, contrast, shell_preferences


class CalculatorTests(unittest.TestCase):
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


class ThemeTests(unittest.TestCase):
    def test_shell_preferences_are_read_only_and_whitelisted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            data = dict(schemaVersion=5, flavour="Mint", appearanceMode="evening",
                        nightStartHour=19, nightEndHour=7, surfaceRoundness=28,
                        reducedMotion=True, motionDessert="jelly", speed=1.5,
                        motionOverrides={"stretch": 1.5, "unknown": {"secret": "private"}},
                        memo="private", weatherLatitude=1)
            raw = json.dumps(data)
            path.write_text(raw)
            prefs = shell_preferences(path, hour=22)
            self.assertEqual(prefs["flavour"], "Mint")
            self.assertTrue(prefs["dark"])
            self.assertTrue(prefs["reduced_motion"])
            self.assertEqual(prefs["radius"], 28)
            self.assertEqual(prefs["motion_settings"]["motionOverrides"], {"stretch": 1.5})
            self.assertNotIn("private", json.dumps(prefs))
            self.assertEqual(path.read_text(), raw)
            self.assertFalse(shell_preferences(path, hour=12)["dark"])
            path.write_text('{"schemaVersion": 999}')
            self.assertEqual(shell_preferences(path), {})
            path.write_text('{"speed": NaN}')
            self.assertEqual(shell_preferences(path), {})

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
