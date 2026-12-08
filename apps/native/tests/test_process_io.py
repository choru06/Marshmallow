import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native import process_io as io
from apps.native.process_io import _parse, rates, IoSampler


def disk(read, written, name='sda', major=8, minor=0):
    return f'{major} {minor} {name} 1 0 {read} 0 2 0 {written} 0 0 0 0\n'


HEADER = ('Inter-| Receive | Transmit\n'
          ' face |bytes packets errs drop fifo frame compressed multicast|'
          'bytes packets errs drop fifo colls carrier compressed\n')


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

    def test_network_headers_are_not_optional(self):
        first_header = HEADER.splitlines(keepends=True)[0]
        for raw in ('', net(1, 2), net(1, 2) + net(3, 4, 'eth1'),
                    'broken\nheader\n' + net(1, 2), first_header,
                    first_header + 'broken\n' + net(1, 2)):
            with self.subTest(raw=raw):
                self.assertIsNone(_parse(raw, False))
        self.assertEqual(_parse(HEADER, False), {})

    def test_counter_grammar_without_per_field_regex_dispatch(self):
        with patch.object(io.re, 'fullmatch', side_effect=AssertionError('per-field regex dispatch')):
            self.assertEqual(io._counter('0' * 20), 0)
            self.assertEqual(io._counter(str(2**64 - 1)), 2**64 - 1)
            for token in ('', '-1', '+1', '0' * 21, '１２', '١٢', '²', '1\n', str(2**64)):
                with self.subTest(token=token), self.assertRaises(ValueError):
                    io._counter(token)
            self.assertEqual(_parse('\n\t\n' + disk(3, 4, 'disk-1'), True),
                             {'8:0:disk-1': ('disk-1', 1536, 2048)})


class IoReadTests(unittest.TestCase):
    def test_read_small_proc_data_without_maximum_allocation(self):
        from unittest.mock import Mock, mock_open
        data = disk(10, 20).encode('ascii')
        stream = Mock()
        stream.read.side_effect = [data, b'']
        opened = mock_open()
        opened.return_value.__enter__.return_value = stream
        with patch.object(Path, 'open', opened):
            self.assertEqual(io._read(Path('/fixture')), data.decode('ascii'))
        self.assertEqual(stream.read.call_count, 2)
        self.assertTrue(all(0 < call.args[0] <= 8192 for call in stream.read.call_args_list))

    def test_short_reads_are_combined_before_decoding(self):
        from unittest.mock import Mock, mock_open
        stream = Mock()
        stream.read.side_effect = [b'first', b'\nsecond', b'\n', b'']
        opened = mock_open()
        opened.return_value.__enter__.return_value = stream
        with patch.object(Path, 'open', opened):
            self.assertEqual(io._read(Path('/fixture')), 'first\nsecond\n')

    def test_read_limit_and_invalid_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'stats'
            for data, expected in ((b'x' * io.MAX_READ, 'x' * io.MAX_READ),
                                   (b'x' * (io.MAX_READ + 1), None),
                                   (b'x' * 8192 + b'\xff', None), (b'', '')):
                with self.subTest(size=len(data)):
                    path.write_bytes(data)
                    self.assertEqual(io._read(path), expected)
