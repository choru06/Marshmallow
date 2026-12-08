"""A utilization result must keep the same counter domain across observations."""
import unittest

from apps.native.process_drm import compare_clients, parse_fdinfo, MAX_FIELDS


def observation(stamp, fields):
    row = parse_fdinfo('drm-driver: xe\ndrm-pdev: 0000:01:00.0\ndrm-client-id: 4\n' + fields)
    row.update(stamp=stamp, fds={3})
    return row


def sample(before, after):
    return compare_clients([observation(1_000_000_000, before)],
                           [observation(2_000_000_000, after)])[0]['engines']


class CounterDomainTests(unittest.TestCase):
    def test_valid_cycles_take_priority_over_time(self):
        a = 'drm-engine-render: 100000000 ns\ndrm-cycles-render: 100\ndrm-total-cycles-render: 1000\n'
        b = 'drm-engine-render: 300000000 ns\ndrm-cycles-render: 150\ndrm-total-cycles-render: 1100\n'
        self.assertEqual(sample(a, b), [{'name': 'render', 'percent': 50.0}])
        self.assertEqual(sample(a, b.replace(': 150', ': 100')), [{'name': 'render', 'percent': 0.0}])

    def test_cycles_disappearing_or_corrupt_never_fall_back_to_time(self):
        a = 'drm-engine-render: 100000000 ns\ndrm-cycles-render: 100\ndrm-total-cycles-render: 1000\n'
        for tail in ('', 'drm-total-cycles-render: 1100\n', 'drm-cycles-render: bad\ndrm-total-cycles-render: 1100\n',
                     'drm-cycles-render: 18446744073709551616\n', 'drm-cycles-render: 150\ndrm-total-cycles-render: bad\n'):
            with self.subTest(tail=tail):
                self.assertEqual(sample(a, 'drm-engine-render: 300000000 ns\n' + tail),
                                 [{'name': 'render', 'percent': None}])

    def test_malformed_or_partial_cycle_fields_in_either_sample(self):
        for tail in ('drm-total-cycles-render: 1000\n', 'drm-cycles-render: bad\n', 'drm-total-cycles-render: bad\n'):
            with self.subTest(tail=tail):
                self.assertEqual(sample('drm-engine-render: 100000000 ns\n' + tail,
                                        'drm-engine-render: 300000000 ns\n'),
                                 [{'name': 'render', 'percent': None}])
                self.assertEqual(sample('drm-engine-render: 100000000 ns\n',
                                        'drm-engine-render: 300000000 ns\n' + tail),
                                 [{'name': 'render', 'percent': None}])

    def test_time_only_engine_keeps_original_result_and_bad_time_is_unknown(self):
        a = 'drm-engine-render: 100000000 ns\ndrm-engine-copy: 100000000 ns\n'
        b = 'drm-engine-render: 300000000 ns\ndrm-engine-copy: bad\n'
        self.assertEqual(sample(a, b), [{'name': 'copy', 'percent': None}, {'name': 'render', 'percent': 20.0}])

    def test_total_only_engine_is_visible_as_unknown(self):
        self.assertEqual(sample('drm-total-cycles-render: 1000\n', 'drm-total-cycles-render: 1100\n'),
                         [{'name': 'render', 'percent': None}])

    def test_invalid_explicit_fields_count_toward_existing_limit(self):
        source = 'drm-driver: xe\ndrm-pdev: 0000:01:00.0\ndrm-client-id: 4\n'
        for kind in ('engine', 'cycles', 'total-cycles'):
            with self.subTest(kind=kind):
                self.assertIsNone(parse_fdinfo(source + ''.join(f'drm-{kind}-e{i}: bad\n' for i in range(MAX_FIELDS + 1))))
