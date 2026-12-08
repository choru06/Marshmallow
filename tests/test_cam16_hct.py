# SPDX-License-Identifier: MIT
"""Numerical and operation-count regressions for the CAM16/HCT helper."""
import math
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import cam16_hct as hct


class Cam16Tests(unittest.TestCase):
    def test_matrix_matches_original_sum_order(self):
        rng = random.Random(42)
        values = [(0., 0., 0.), hct.D65, (1e16, 1., -1e16)]
        values.extend(tuple(rng.uniform(-100, 100) for _ in range(3)) for _ in range(256))
        for matrix in (hct.RGB_XYZ, hct.XYZ_RGB, hct.XYZ_CONE, hct.CONE_XYZ):
            for xyz in values:
                expected = tuple(sum(a * b for a, b in zip(row, xyz)) for row in matrix)
                self.assertEqual(hct.mat(matrix, xyz), expected)

    def test_converged_newton_step_is_not_recomputed(self):
        for args, expected in (((0, 20, 40), (121, 84, 95)),
                               ((142, 22, 92), (214, 240, 201)),
                               ((270, 48, 40), (58, 91, 169)),
                               ((0, 150, 50), None)):
            with self.subTest(args=args), patch.object(hct, '_xyz_from_jch', wraps=hct._xyz_from_jch) as convert:
                self.assertEqual(hct.rgb_at_tone(*args), expected)
                self.assertNotEqual(convert.call_args_list[-1], convert.call_args_list[-2])

    def test_exhausted_iterations_still_check_the_final_updated_j(self):
        tone = 50
        target = hct.y_from_tone(tone)
        # Never converge within the 12 steps; the thirteenth observation is
        # valid and in gamut. Reusing step 12 would incorrectly return None.
        final = tuple(v * target / 100 for v in hct.D65)
        with patch.object(hct, '_xyz_from_jch', side_effect=[(0., target * 1.01, 0.)] * 12 + [final]) as convert:
            self.assertEqual(hct.rgb_at_tone(0, 20, tone), (119, 119, 119))
            self.assertEqual(convert.call_count, 13)
            self.assertNotEqual(convert.call_args_list[-1], convert.call_args_list[-2])

    def test_gamut_solver_and_reference_primaries(self):
        for rgb, expected in (((255, 0, 0), (27.408, 113.358, 53.233)),
                              ((0, 255, 0), (142.140, 108.410, 87.737)),
                              ((0, 0, 255), (282.788, 87.231, 32.302))):
            for actual, reference in zip(hct.hct_from_rgb(rgb), expected):
                self.assertAlmostEqual(actual, reference, delta=.02)
        for hue in range(0, 360, 30):
            for tone in (40, 60, 92):
                rgb = hct.solve_hct(hue, 48, tone)
                self.assertTrue(all(0 <= v <= 255 for v in rgb))
                self.assertAlmostEqual(hct.hct_from_rgb(rgb)[2], tone, delta=.6)
        with self.assertRaises(ValueError):
            hct.solve_hct(math.nan, 48, 40)


    def test_rgb_xyz_table_preserves_exact_products_and_hct(self):
        rng = random.Random(20261209)
        colors = [(0, 0, 0), (255, 255, 255), (1., 2., 3.), (True, False, 1),
                  (-1, 256, 300)] + [tuple(rng.randrange(256) for _ in range(3)) for _ in range(4096)]

        def original(red, green, blue):
            return hct.mat(hct.RGB_XYZ, (hct.linear(red), hct.linear(green), hct.linear(blue)))

        expected = [original(*rgb) for rgb in colors]
        self.assertEqual([hct._rgb_xyz(*rgb) for rgb in colors], expected)
        with patch.object(hct, '_rgb_xyz', side_effect=original):
            old = [hct.hct_from_rgb(rgb) for rgb in colors]
        self.assertEqual([hct.hct_from_rgb(rgb) for rgb in colors], old)

    def test_fixed_channel_transforms_preserve_generic_matrix_semantics(self):
        rng = random.Random(717)
        for values in [hct.D65, (1e16, 1., -1e16)] + [
                tuple(rng.uniform(-100, 100) for _ in range(3)) for _ in range(1024)]:
            expected = tuple(hct.adapt(value * factor) for value, factor in
                             zip(tuple(sum(a*b for a,b in zip(row, values))
                                       for row in hct.XYZ_CONE), hct._RGB_D))
            self.assertEqual(hct.adapted_xyz(values), expected)
            for matrix in (hct.XYZ_CONE[:2], list(hct.XYZ_CONE), hct.XYZ_CONE):
                rows = tuple(matrix)
                self.assertEqual(hct.mat(matrix, values),
                                 tuple(sum(a*b for a,b in zip(row, values)) for row in rows))
        for rgb in [(0, 0, 0), (255, 255, 255), (12.5, 50.5, 249.25), (1, 2, 3)]:
            self.assertEqual(hct.hct_from_rgb(iter(rgb)), hct.hct_from_rgb(rgb))

if __name__ == '__main__':
    unittest.main()
