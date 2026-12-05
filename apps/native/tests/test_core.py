import unittest
from apps.native.core import calculate, theme_snapshot, FLAVOURS, contrast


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


class ThemeTests(unittest.TestCase):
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
