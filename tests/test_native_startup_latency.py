"""The startup harness rejects incomplete/misordered observations."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch
import benchmark_native_startup as harness
from benchmark_native_startup import PHASES, validate_sample, percentiles, summarize, sample_launch, compare_metrics


class StartupBenchmarkTests(unittest.TestCase):
    def record(self):
        return {'app': 'files', 'mode': 'offscreen-software', 'qt': '6.12.1',
                'verified': True, 'settings_fixture': 'absent', 'settings_verified': False, 'timestamps_ns': dict(zip(PHASES, (11, 12, 13, 14, 15, 16, 17)))}

    def test_data_may_follow_or_precede_first_frame(self):
        for first, data in [(12, 13), (13, 12)]:
            row = self.record()
            row['timestamps_ns'].update(first_frame=first, data_ready=data)
            self.assertEqual(validate_sample(row, 10)['elapsed_ms']['input_to_frame'], 2e-6)

    def test_reject_incomplete_or_early_frame_and_unverified_input(self):
        for field in PHASES:
            row = self.record()
            del row['timestamps_ns'][field]
            with self.assertRaises(ValueError):
                validate_sample(row, 10)
        for field, value in [('root', 9), ('ready_frame', 11), ('input_start', 13),
                             ('input_frame', 15), ('data_ready', True)]:
            row = self.record()
            row['timestamps_ns'][field] = value
            with self.assertRaises(ValueError):
                validate_sample(row, 10)
        row = self.record()
        row['verified'] = False
        with self.assertRaises(ValueError):
            validate_sample(row, 10)

    def test_percentiles_require_100_for_p99(self):
        self.assertEqual(percentiles(list(range(100))), dict(count=100,p50=49,p95=94,p99=98))
        self.assertIsNone(percentiles([1,2,3])['p99'])
        for bad in ([], [float('nan')], [-1], [True]):
            with self.assertRaises(ValueError):
                percentiles(bad)

    def test_mixed_runtime_rejected(self):
        first = validate_sample(self.record(), 10)
        row = self.record()
        row['qt'] = 'other'
        second = validate_sample(row, 10)
        with self.assertRaises(ValueError):
            summarize([first, second])


    def test_configured_sample_requires_verified_theme_and_separate_cohort(self):
        row = self.record()
        row['settings_fixture'] = 'custom-theme'
        with self.assertRaisesRegex(ValueError, 'settings fixture'):
            validate_sample(row, 10)
        row['settings_verified'] = True
        configured = validate_sample(row, 10)
        with self.assertRaises(ValueError):
            summarize([validate_sample(self.record(), 10), configured])

    def test_configured_theme_contract(self):
        theme = dict(flavour='Mint', dark=True, radius=24, fontChoice='rounded',
                     highContrast=True, paletteSource='shared', motionAvailable=True,
                     reducedMotion=False, fontFamily='fixture',
                     pageMotionSettings={'reducedMotion': False,
                                         'motionOverrides': harness.CUSTOM_SHELL_SETTINGS['motionOverrides']})
        harness.verify_theme_fixture(theme)
        for key in ('paletteSource', 'motionAvailable', 'fontFamily', 'pageMotionSettings'):
            with self.assertRaises(ValueError):
                harness.verify_theme_fixture({**theme, key: None if key != 'pageMotionSettings' else {}})


class ProfileModeTests(unittest.TestCase):
    def test_fresh_and_primed_profiles_are_separate_and_cleaned(self):
        seen = []
        prime = []
        def observe(root, app, env=None):
            seen.append(env)
            if env is not None:
                home = Path(env['HOME'])
                self.assertEqual(len(list(home.iterdir())), 100)
                self.assertTrue((home / 'z-target.dat').is_file())
                cache = Path(env['XDG_CACHE_HOME']) / 'fixture'
                existed = cache.exists()
                cache.touch()
                return {'primed': existed}
            return {'fresh': True}
        with patch.object(harness, 'launch', side_effect=observe):
            self.assertEqual(sample_launch(Path('.'), 'files', 'fresh', prime), {'fresh': True})
            self.assertEqual(prime, [])
            for _ in range(2):
                self.assertEqual(sample_launch(Path('.'), 'files', 'primed', prime), {'primed': True})
        self.assertEqual(prime, [{'primed': False}, {'primed': False}])
        self.assertIs(seen[1], seen[2])
        self.assertIs(seen[3], seen[4])
        self.assertNotEqual(seen[1]['HOME'], seen[3]['HOME'])
        self.assertFalse(Path(seen[1]['HOME']).exists())
        self.assertFalse(Path(seen[3]['HOME']).exists())

    def test_failed_prime_never_launches_measured_sample(self):
        prime = []
        with patch.object(harness, 'launch', side_effect=ValueError('failed prime')) as launch:
            with self.assertRaisesRegex(ValueError, 'failed prime'):
                sample_launch(Path('.'), 'calculator', 'primed', prime)
            launch.assert_called_once()
        self.assertEqual(prime, [])

    def test_configured_profiles_are_private_and_primed_without_rewriting(self):
        seen, prime = [], []
        def observe(root, app, env):
            self.assertEqual(env['MM_STARTUP_SETTINGS_FIXTURE'], 'custom-theme')
            path = Path(env['XDG_CONFIG_HOME']) / 'marshmallow-touch.json'
            self.assertEqual(json.loads(path.read_text()), harness.CUSTOM_SHELL_SETTINGS)
            seen.append(path)
            return {'fixture': str(path)}
        with patch.object(harness, 'launch', side_effect=observe):
            sample_launch(Path('.'), 'calculator', 'fresh', prime, 'custom-theme')
            self.assertEqual(prime, [])
            sample_launch(Path('.'), 'calculator', 'primed', prime, 'custom-theme')
        self.assertEqual(len(prime), 1)
        self.assertEqual(seen[1], seen[2])
        self.assertNotEqual(seen[0], seen[1])
        self.assertTrue(all(not path.exists() for path in seen))
        with harness.profile_environment('calculator') as env:
            self.assertFalse((Path(env['XDG_CONFIG_HOME']) / 'marshmallow-touch.json').exists())


    def test_compare_does_not_fabricate_missing_p99(self):
        baseline = {'files': {'ready_frame': dict(count=2, p50=10, p95=20, p99=None)}}
        candidate = {'files': {'ready_frame': dict(count=2, p50=5, p95=10, p99=None)}}
        self.assertEqual(compare_metrics(baseline, candidate),
                         {'files': {'ready_frame': dict(p50_speedup=2, p95_speedup=2, p99_speedup=None)}})
        candidate['files']['ready_frame']['count'] = 3
        with self.assertRaises(ValueError):
            compare_metrics(baseline, candidate)


if __name__ == '__main__':
    unittest.main()
