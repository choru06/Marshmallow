import tempfile
import time
from unittest.mock import patch
import unittest
from pathlib import Path
from apps.native.process_io import _parse, rates, IoSampler


def disk(read, written, name='sda', major=8, minor=0):
    return f'{major} {minor} {name} 1 0 {read} 0 2 0 {written} 0 0 0 0\n'


HEADER = ('Inter-| Receive | Transmit\n'
          ' face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n')


def net(rx, tx, name='eth0'):
    return f'{name}: {rx} 0 0 0 0 0 0 0 {tx} 0 0 0 0 0 0 0\n'


class IoTests(unittest.TestCase):
    def test_disk_sectors_and_distinct_devices(self):
        first = _parse(disk(10, 20) + disk(30, 40, 'sda1', minor=1), True)
        second = _parse(disk(14, 26) + disk(34, 46, 'sda1', minor=1), True)
        rows = rates(first, second, 2)['devices']
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0]['first'], rows[0]['second']), (1024, 1536))
        self.assertEqual(rows[1]['first'], 1024)

    def test_network_bytes_and_real_zero(self):
        first = _parse(HEADER + net(100, 200), False)
        second = _parse(HEADER + net(100, 240), False)
        row = rates(first, second, 2)['devices'][0]
        self.assertEqual((row['first'], row['second']), (0, 20))

    def test_reset_gap_new_device_and_first_sample(self):
        first = _parse(disk(10, 20), True)
        for second, elapsed in [(_parse(disk(9, 21), True), 2),
                                (_parse(disk(11, 21), True), 6),
                                (_parse(disk(11, 21, minor=1), True), 2)]:
            self.assertIsNone(rates(first, second, elapsed)['devices'][0]['first'])
        self.assertIsNone(rates(None, first, 2)['devices'][0]['first'])
        self.assertEqual(rates(first, None, 2)['status'], 'unavailable')

    def test_malformed_and_duplicate(self):
        self.assertIsNone(_parse(disk(1, 1) * 2, True))
        self.assertIsNone(_parse(disk(-1, 1), True))
        self.assertIsNone(_parse('a' * 262145, True))
        self.assertIsNone(_parse(HEADER + net(2**64, 1), False))

    def test_bounded_device_rows(self):
        rows = _parse(''.join(disk(1, 2, f'd{i}', minor=i) for i in range(40)), True)
        result = rates(None, rows, 1)
        self.assertEqual(result['status'], 'limited')
        self.assertEqual(len(result['devices']), 32)

    def test_sampler_partial_failure_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'net').mkdir()
            (root / 'diskstats').write_text(disk(1, 2))
            path = root / 'net/dev'
            path.write_text(HEADER + net(10, 20))
            sample = IoSampler()
            self.assertIsNone(sample(root, lambda: 1)['network']['devices'][0]['first'])
            (root / 'diskstats').unlink()
            path.write_text(HEADER + net(20, 40))
            result = sample(root, lambda: 3)
            self.assertEqual(result['disk']['status'], 'unavailable')
            self.assertEqual(result['network']['devices'][0]['first'], 5)
            (root / 'diskstats').write_text(disk(10, 20))
            self.assertIsNone(sample(root, lambda: 5)['disk']['devices'][0]['first'])

    def test_independent_observation_intervals(self):
        sample = IoSampler()
        readings = [disk(10, 20), HEADER + net(100, 200),
                    disk(14, 26), HEADER + net(140, 280)]
        with patch('apps.native.process_io._read', side_effect=readings):
            clock = iter([1.0, 1.5, 3.0, 5.5]).__next__
            sample(clock=clock)
            result = sample(clock=clock)
        self.assertEqual(result['disk']['devices'][0]['first'], 1024)
        self.assertEqual(result['network']['devices'][0]['first'], 10)

    def test_suspend_gap_invalidates_both_then_recovers(self):
        sample = IoSampler()
        readings = [disk(10, 20), HEADER + net(100, 200),
                    disk(14, 26), HEADER + net(140, 280),
                    disk(18, 30), HEADER + net(160, 300)]
        with patch('apps.native.process_io._read', side_effect=readings), \
             patch('apps.native.process_io.time.clock_gettime', side_effect=[1, 1, 61, 61, 63, 63]) as clock:
            sample()
            expired = sample()
            recovered = sample()
        for kind in ('disk', 'network'):
            self.assertIsNone(expired[kind]['devices'][0]['first'])
            self.assertIsNotNone(recovered[kind]['devices'][0]['first'])
        self.assertEqual([call.args for call in clock.call_args_list], [(time.CLOCK_BOOTTIME,)] * 6)

    def test_network_headers_are_not_optional(self):
        for raw in ('', net(1, 2), net(1, 2) + net(3, 4),
                    'broken\nheader\n' + net(1, 2), HEADER.splitlines()[0]):
            with self.subTest(raw=raw):
                self.assertIsNone(_parse(raw, False))
        self.assertEqual(_parse(HEADER, False), {})
