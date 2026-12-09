"""The startup harness rejects incomplete/misordered observations."""
import unittest
from benchmark_native_startup import PHASES, validate_sample, percentiles, summarize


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


if __name__ == '__main__':
    unittest.main()
