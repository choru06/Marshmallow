"""CPU measurement and ordering contracts for process snapshots."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.processes import parse_stat, read_processes, sample_processes, cpu_percent, select_processes


def stat(pid, ticks=0, start=100, rss=2, name='worker'):
    fields = ['S'] + ['0'] * 21
    fields[11], fields[12], fields[19], fields[21] = str(ticks), '0', str(start), str(rss)
    return f'{pid} ({name}) ' + ' '.join(fields) + '\n'


def row(pid, ticks, stamp, start=100, rss=10):
    return dict(pid=pid, name='worker', state='S', rssBytes=rss,
                cpuTicks=ticks, startTicks=start, sampledNs=stamp)


class CpuTests(unittest.TestCase):
    def test_counter_parsing_and_rejection(self):
        r = parse_stat(stat(42, 12, 123), 42, 4096, include_cpu=True)
        self.assertEqual((r['cpuTicks'], r['startTicks']), (12, 123))
        with self.assertRaises(ValueError):
            parse_stat(stat(42, -1), 42, 4096, include_cpu=True)

    def test_printable_ascii_name_skips_category_lookup(self):
        with patch('apps.native.processes.unicodedata.category', wraps=__import__('unicodedata').category) as category:
            for name in ('worker', 'Blender ) Render', 'A' * 200):
                self.assertEqual(parse_stat(stat(42, name=name), 42, 4096)['name'], name[:128])
            category.assert_not_called()

    def test_name_sanitization_stays_bounded_and_preserves_unicode(self):
        import unicodedata
        for name in ('한글 Café 😀', 'a\n\t\x7f\u202e\ue000b', '한' * 127 + '\u200d' + 'x' * 200):
            expected = ''.join(' ' if unicodedata.category(c).startswith('C') else c for c in name[:128])
            with patch('apps.native.processes.unicodedata.category', wraps=unicodedata.category) as category:
                self.assertEqual(parse_stat(stat(42, name=name), 42, 4096, include_cpu=True)['name'], expected)
                self.assertLessEqual(category.call_count, 128)

    def test_stat_ignores_only_fields_after_rss(self):
        base = stat(42, 12, 123)
        for suffix in ('', '  0  99\t17\n', ' ignored tail\n'):
            self.assertEqual(parse_stat(base.rstrip() + suffix, 42, 4096, include_cpu=True),
                             parse_stat(base, 42, 4096, include_cpu=True))
        with self.assertRaises(ValueError):
            parse_stat(base.rsplit(None, 1)[0], 42, 4096, include_cpu=True)

    def test_one_core_scale_and_zero(self):
        a = row(7, 100, 1_000_000_000)
        self.assertEqual(cpu_percent(a, row(7, 200, 2_000_000_000), 100), 100.0)
        self.assertEqual(cpu_percent(a, row(7, 350, 2_000_000_000), 100), 250.0)
        self.assertEqual(cpu_percent(a, row(7, 100, 2_000_000_000), 100), 0.0)

    def test_reuse_and_invalid_interval(self):
        a = row(7, 100, 1_000_000_000)
        for b in (row(8, 200, 2_000_000_000), row(7, 200, 2_000_000_000, start=101),
                  row(7, 99, 2_000_000_000), row(7, 200, 1_000_000_001),
                  row(7, 200, 10_000_000_000)):
            self.assertIsNone(cpu_percent(a, b, 100))
        self.assertIsNone(cpu_percent(None, a, 100))
        self.assertIsNone(cpu_percent(a, a, 0))

    def test_real_snapshot_uses_boot_clock_for_process_rate(self):
        import time
        from apps.native.processes import _read_snapshot
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / '42').mkdir()
            path = root / '42' / 'stat'
            path.write_text(stat(42, ticks=100))
            with patch('apps.native.processes.time.clock_gettime_ns', side_effect=[1_000_000_000, 1_000_000_000, 61_000_000_000, 61_000_000_000]) as clock:
                before = _read_snapshot(root, include_cpu=True)['rows'][0]
                path.write_text(stat(42, ticks=200))
                after = _read_snapshot(root, include_cpu=True)['rows'][0]
            self.assertIsNone(cpu_percent(before, after, 100))
            self.assertEqual([call.args for call in clock.call_args_list], [(time.CLOCK_BOOTTIME,)] * 4)

    def test_sample_joins_identity_and_drops_raw_counters(self):
        before = {'rows': [row(7, 100, 1_000_000_000), row(8, 5, 1_000_000_000)], 'skipped': 0, 'limited': False}
        after = {'rows': [row(7, 150, 2_000_000_000), row(8, 10, 2_000_000_000, start=101), row(9, 0, 2_000_000_000)], 'skipped': 2, 'limited': True}
        with patch('apps.native.processes._read_snapshot', side_effect=[before, after]), patch('apps.native.processes.time.sleep') as sleep:
            result = sample_processes(clock_ticks=100)
        sleep.assert_called_once_with(0.35)
        self.assertEqual([r['cpuPercent'] for r in result['rows']], [50., None, None])
        self.assertEqual(set(result['rows'][0]), {'pid','name','state','rssBytes','cpuPercent'})
        self.assertEqual((result['skipped'], result['limited']), (2, True))

    def test_sort_filter_before_limit_and_unknown_last(self):
        rows = [dict(pid=1, name='big', rssBytes=900, cpuPercent=None),
                dict(pid=2, name='worker', rssBytes=10, cpuPercent=0),
                dict(pid=3, name='Blender', rssBytes=1, cpuPercent=150)]
        self.assertEqual([r['pid'] for r in select_processes(rows, '', 'cpu', 2)], [3,2])
        self.assertEqual([r['pid'] for r in select_processes(rows, '', 'memory', 2)], [1,2])
        self.assertEqual([r['pid'] for r in select_processes(rows, 'blender', 'memory', 1)], [3])
        self.assertEqual([r['pid'] for r in select_processes(rows, '', 'cpu', 3)], [3,2,1])

    def test_details_are_separate_from_public_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '42'
            path.mkdir()
            fields = ['S'] + ['0'] * 21
            fields[1], fields[17], fields[19], fields[21] = '5', '4', '123', '2'
            (path / 'stat').write_text('42 (worker) ' + ' '.join(fields) + '\n')
            with patch('apps.native.processes.time.sleep'):
                result = sample_processes(Path(tmp), include_details=True)
            public = result['rows'][0]
            self.assertEqual((public['parentPid'], public['threads']), (5, 4))
            self.assertNotIn('startTicks', public)
            self.assertNotIn('inode', public)
            self.assertEqual(result['identities'][42]['startTicks'], 123)
            self.assertEqual(result['identities'][42]['inode'], path.stat().st_ino)

    def test_stat_reader_handles_short_reads_and_bounds(self):
        from apps.native.processes import _read_stat, MAX_STAT
        for chunks, expected in (([b'abc', b'def', b''], b'abcdef'),
                                 ([b'x' * MAX_STAT, b'y'], b'x' * MAX_STAT + b'y'),
                                 ([b'x' * MAX_STAT, b''], b'x' * MAX_STAT)):
            with self.subTest(length=len(expected)), patch('apps.native.processes.os.read', side_effect=chunks) as read:
                self.assertEqual(_read_stat(7), expected)
                sizes = [call.args[1] for call in read.call_args_list]
                self.assertEqual(sizes, [MAX_STAT + 1 - sum(map(len, chunks[:i]))
                                         for i in range(len(chunks))])

    def test_snapshot_keeps_exact_size_limit_and_skips_oversize(self):
        from apps.native.processes import _read_snapshot, MAX_STAT
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid, size in ((42, MAX_STAT), (43, MAX_STAT + 1)):
                p = root / str(pid); p.mkdir()
                raw = stat(pid).encode('ascii')
                (p / 'stat').write_bytes(raw + b' ' * (size - len(raw)))
            result = _read_snapshot(root, include_cpu=True)
            self.assertEqual([r['pid'] for r in result['rows']], [42])
            self.assertEqual(result['skipped'], 1)

    def test_each_identity_field_mismatch_invalidates_cpu(self):
        a = dict(row(7, 100, 1_000_000_000), uid=1000, device=2, inode=3)
        b = dict(a, cpuTicks=200, sampledNs=2_000_000_000)
        self.assertEqual(cpu_percent(a, b, 100), 100.0)
        for field in ('uid', 'device', 'inode'):
            with self.subTest(field=field):
                self.assertIsNone(cpu_percent(a, dict(b, **{field: b[field] + 1}), 100))
                missing = dict(b); del missing[field]
                self.assertIsNone(cpu_percent(a, missing, 100))

    def test_real_fixture_snapshot_counters(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / '42'; p.mkdir(); (p/'stat').write_text(stat(42, 123))
            r = read_processes(Path(tmp), page_size=4096)
            self.assertEqual(r['rows'][0], {'pid':42,'name':'worker','state':'S','rssBytes':8192})

if __name__ == '__main__':
    unittest.main()
