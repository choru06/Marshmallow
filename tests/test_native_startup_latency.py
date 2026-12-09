"""The startup harness rejects incomplete/misordered observations."""
import unittest
from pathlib import Path
from unittest.mock import patch
import benchmark_native_startup as harness
from benchmark_native_startup import PHASES, validate_sample, percentiles, summarize, sample_launch, compare_metrics


class StartupBenchmarkTests(unittest.TestCase):
    def record(self):
        return {'app': 'files', 'mode': 'offscreen-software', 'qt': '6.12.1',
                'verified': True, 'timestamps_ns': dict(zip(PHASES, (11, 12, 13, 14, 15, 16, 17)))}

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
