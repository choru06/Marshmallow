"""Keep CPU rate observations bounded without losing process metadata."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import processes as proc


def stat(pid, ticks):
    fields = ['S'] + ['0'] * 21
    fields[11], fields[19], fields[21] = str(ticks), '100', '2'
    return f'{pid} (worker) ' + ' '.join(fields) + '\n'


class ObservationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / '42'
        self.path.mkdir()
        (self.path / 'stat').write_text(stat(42, 100))

    def scan(self, ticks, stamps):
        (self.path / 'stat').write_text(stat(42, ticks))
        with patch.object(proc.time, 'clock_gettime_ns', side_effect=stamps):
            return proc._read_snapshot(self.root, include_cpu=True)

    def test_stalled_read_cannot_be_reused_as_baseline(self):
        # Counter data may have been collected at the beginning of a long read.
        before = self.scan(100, [1_000_000_000, 7_000_000_000])
        after = self.scan(200, [8_000_000_000, 8_000_000_000])
        self.assertEqual(before['rows'][0]['sampledNs'], None)
        self.assertIsNone(proc.cpu_percent(before['rows'][0], after['rows'][0], 100))
        fresh = self.scan(250, [9_000_000_000, 9_000_000_000])
        self.assertEqual(proc.cpu_percent(after['rows'][0], fresh['rows'][0], 100), 50.)

    def test_clock_errors_preserve_process_identity_and_memory(self):
        for stamps in ([OSError('clock'), 1_000_000_000], [1_000_000_000, OSError('clock')],
                       [2_000_000_000, 1_000_000_000], [-1, 1], [float('nan'), 1]):
            with self.subTest(stamps=stamps):
                snapshot = self.scan(100, stamps)
                self.assertEqual(snapshot['skipped'], 0)
                self.assertEqual(len(snapshot['rows']), 1)
                self.assertIsNone(snapshot['rows'][0]['sampledNs'])
                combined = proc.combine_process_samples(snapshot, snapshot, 100, include_details=True)
                self.assertEqual(combined['rows'][0]['rssBytes'], 2 * os.sysconf('SC_PAGE_SIZE'))
                self.assertIsNone(combined['rows'][0]['cpuPercent'])
                self.assertEqual(combined['identities'][42]['inode'], self.path.stat().st_ino)

    def test_clock_is_checked_on_both_sides_of_actual_read(self):
        now = 1_000_000_000
        original = proc._read_stat
        def read(fd):
            nonlocal now
            data = original(fd)
            now += 6_000_000_000
            return data
        with patch.object(proc.time, 'clock_gettime_ns', side_effect=lambda _: now) as clock, \
                patch.object(proc, '_read_stat', side_effect=read):
            snapshot = proc._read_snapshot(self.root, include_cpu=True)
        self.assertIsNone(snapshot['rows'][0]['sampledNs'])
        self.assertEqual([call.args for call in clock.call_args_list], [(proc.time.CLOCK_BOOTTIME,)] * 2)

    def test_memory_only_scan_does_not_read_clock(self):
        with patch.object(proc.time, 'clock_gettime_ns', side_effect=AssertionError('unexpected clock')) as clock:
            snapshot = proc.read_processes(self.root)
        self.assertEqual(snapshot['rows'][0]['pid'], 42)
        clock.assert_not_called()

    def test_valid_rate_and_invalid_stamp_do_not_raise(self):
        before = self.scan(100, [1_000_000_000, 1_000_000_000])['rows'][0]
        after = self.scan(200, [2_000_000_000, 2_000_000_000])['rows'][0]
        self.assertEqual(proc.cpu_percent(before, after, 100), 100.)
        for stamp in (None, -1, float('nan'), True):
            with self.subTest(stamp=stamp):
                self.assertIsNone(proc.cpu_percent(dict(before, sampledNs=stamp), after, 100))
                self.assertIsNone(proc.cpu_percent(before, dict(after, sampledNs=stamp), 100))
