import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native import process_resources as resources

from apps.native.process_resources import (parse_cpu, cpu_usage, parse_memory, read_gpus,
                                            read_cpu, read_resources, append_history)


class ResourceTests(unittest.TestCase):
    def test_cpu_guest_not_double_counted(self):
        a = parse_cpu('cpu 10 0 10 80 0 0 0 0 5 0')
        b = parse_cpu('cpu 30 0 20 150 0 0 0 0 15 0')
        self.assertEqual(cpu_usage(a, b), 30.0)
        self.assertEqual(cpu_usage(a, tuple(x + (10 if i == 3 else 0) for i, x in enumerate(a))), 0.0)
        self.assertIsNone(cpu_usage(a, a))
        self.assertIsNone(cpu_usage(b, a))
        self.assertIsNone(cpu_usage(None, b))

    def test_cpu_bad_input(self):
        for text in ('cpu0 1 2 3 4', 'cpu 1 2 3', 'cpu 1 2 -3 4', 'cpu 1 2 3 4 x', 'cpu 1 2 3 4 5 6 7 8 9 10 11'):
            self.assertIsNone(parse_cpu(text))
        self.assertEqual(parse_cpu('cpu 1 2 3 4'), (1, 2, 3, 4, 0, 0, 0, 0))

    def test_cpu_rows_ignore_large_unrelated_kernel_counters(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = b'cpu 10 0 20 100\ncpu0 1 2 3 4\ncpu1 5 6 7 8\n'
            path = root / 'stat'
            expected = {'cpu': (10, 0, 20, 100, 0, 0, 0, 0),
                        'cpu0': (1, 2, 3, 4, 0, 0, 0, 0),
                        'cpu1': (5, 6, 7, 8, 0, 0, 0, 0)}
            for tail in (b'', b'intr '+b'0 '*150000+b'\n', b'intr '+b'0 '*500000+b'\n', b'intr 0\n\xff'):
                path.write_bytes(prefix + tail)
                self.assertEqual(resources.read_cpu_rows(root), expected)

    def test_cpu_rows_still_reject_invalid_cpu_fields_and_bound_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'stat'
            prefix = b'cpu 1 2 3 4\n'
            for bad in (b'cpu 1 2 3 4\n', b'cpu0 1 2 3 -4\n', b'cpu0 1 2 3 \xff\n',
                        b'cpu0 '+b' '*1024+b'1 2 3 4\n'):
                path.write_bytes(prefix+bad)
                self.assertEqual(resources.read_cpu_rows(root), {})
            path.write_bytes(prefix + b''.join(f'cpu{i} 1 2 3 4\n'.encode() for i in range(300)))
            rows = resources.read_cpu_rows(root)
            self.assertEqual(len(rows), 257)
            self.assertIn('cpu255', rows)
            self.assertNotIn('cpu256', rows)
            path.unlink()
            self.assertEqual(resources.read_cpu_rows(root), {})

    def test_memory(self):
        self.assertEqual(parse_memory('MemTotal: 1024 kB\nMemAvailable: 256 kB\n'),
                         {'totalBytes': 1048576, 'usedBytes': 786432, 'percent': 75.0})
        for text in ('MemTotal: 0 kB\nMemAvailable: 0 kB', 'MemTotal: 10 kB\nMemAvailable: 20 kB',
                     'MemTotal: 10 kB', 'MemTotal: 10 kB\nMemTotal: 10 kB\nMemAvailable: 5 kB',
                     'MemTotal: 10 MB\nMemAvailable: 5 kB'):
            self.assertIsNone(parse_memory(text))

    def test_gpu_capability_and_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for card, vendor in [('card0', '0x1002'), ('card1', '0x10de'), ('card2', '0x8086'), ('card0-DP-1', '0x1002')]:
                p = root / card / 'device'; p.mkdir(parents=True)
                (p/'vendor').write_text(vendor)
                (p/'device').write_text('0x1234')
                (p/'class').write_text('0x030000')
            p = root/'card0'/'device'
            (p/'driver').symlink_to('/sys/bus/pci/drivers/amdgpu')
            (p/'gpu_busy_percent').write_text('0\n')
            (p/'mem_info_vram_used').write_text('1024\n')
            (p/'mem_info_vram_total').write_text('2048\n')
            result = read_gpus(root)
            self.assertEqual([r['card'] for r in result['devices']], ['card0', 'card1', 'card2'])
            self.assertEqual(result['devices'][0]['busyPercent'], 0)
            self.assertEqual(result['devices'][0]['vramUsedBytes'], 1024)
            self.assertIsNone(result['devices'][1]['busyPercent'])
            self.assertIsNone(result['devices'][2]['vramTotalBytes'])
            (p/'gpu_busy_percent').write_text('101')
            (p/'mem_info_vram_used').write_text('4096')
            row = read_gpus(root)['devices'][0]
            self.assertIsNone(row['busyPercent'])
            self.assertIsNone(row['vramUsedBytes'])
            self.assertIsNone(row['vramTotalBytes'])

    def test_explicit_intel_samples_overlap_and_keep_card_order_and_cap(self):
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(5):
                device = root/f'card{i}'/'device'
                device.mkdir(parents=True)
                (device/'vendor').write_text('0x8086')
                (device/'device').write_text('0x1234')
                (device/'driver').symlink_to('/sys/bus/pci/drivers/xe')
            barrier = threading.Barrier(4)

            def sample(path, card, driver):
                self.assertEqual(path, root)
                self.assertEqual(driver, 'xe')
                barrier.wait(timeout=5)
                return {'engines': [{'name': 'rcs0', 'percent': int(card[4:])}],
                        'vramUsedBytes': None, 'vramTotalBytes': None}

            with patch.object(resources, 'query_intel', side_effect=sample) as query:
                self.assertEqual(len(read_gpus(root)['devices']), 5)
                query.assert_not_called()
                rows = read_gpus(root, intel=True)['devices']
                self.assertEqual(query.call_count, 4)
                self.assertEqual([row['card'] for row in rows], [f'card{i}' for i in range(5)])
                self.assertEqual([row['engines'][0]['percent'] for row in rows[:4]], list(range(4)))
                self.assertTrue(all(row['intelSampled'] for row in rows[:4]))
                self.assertNotIn('intelSampled', rows[4])

    def test_single_intel_sample_stays_on_calling_thread(self):
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root/'card0'/'device'
            device.mkdir(parents=True)
            (device/'vendor').write_text('0x8086')
            (device/'driver').symlink_to('/sys/bus/pci/drivers/i915')
            caller = threading.get_ident()

            def sample(path, card, driver):
                self.assertEqual(threading.get_ident(), caller)
                return {'engines': [], 'vramUsedBytes': None, 'vramTotalBytes': None}

            with patch.object(resources, 'query_intel', side_effect=sample) as query:
                row = read_gpus(root, intel=True)['devices'][0]
                query.assert_called_once_with(root, 'card0', 'i915')
                self.assertTrue(row['intelSampled'])

    def test_gpu_unavailable_and_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(read_gpus(root/'missing')['status'], 'unavailable')
            self.assertEqual(read_gpus(root)['status'], 'empty')
            for i in range(18):
                p = root/f'card{i}'/'device'; p.mkdir(parents=True)
                (p/'vendor').write_text('0x1002')
            result = read_gpus(root)
            self.assertEqual(len(result['devices']), 16)
            self.assertEqual(result['status'], 'limited')
            self.assertIsNone(result['devices'][0]['busyPercent'])

    def test_real_fixture_and_partial_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'stat').write_text('cpu 10 0 10 80\ncpu0 10 0 10 80\n')
            before = read_cpu(root)
            (root/'stat').write_text('cpu 20 0 20 160\n')
            (root/'meminfo').write_text('MemTotal: 1024 kB\nMemAvailable: 512 kB\n')
            result = read_resources(before, root, root/'missing')
            self.assertEqual(result['cpuPercent'], 20.0)
            self.assertEqual(result['memory']['percent'], 50.0)
            self.assertEqual(result['gpu']['status'], 'unavailable')
            (root/'meminfo').unlink()
            self.assertIsNone(read_resources(before, root, root/'missing')['memory'])

    def test_io_history_is_bounded_and_gap_has_no_rates(self):
        io = {'disk': {'status': 'ok', 'devices': [{'id': '8:0:sda', 'name': 'sda', 'first': 512, 'second': 0}]}}
        history = append_history([], {'io': io}, 1)
        history = append_history(history, {}, 8)
        self.assertEqual(history[0]['io'], io)
        self.assertNotIn('io', history[1])
        self.assertEqual(history[2]['io'], {})

    def test_history_bound_gaps_and_unknown(self):
        history = []
        for i in range(65):
            history = append_history(history, {'cpuPercent': 0., 'memory': {'percent': 80.}}, i * 2)
        self.assertEqual(len(history), 60)
        self.assertEqual(history[0]['stamp'], 10)
        history = append_history(history, {'cpuPercent': None, 'memory': None}, 140)
        self.assertIsNone(history[-1]['cpu'])
        self.assertIsNone(history[-1]['memory'])
        self.assertIsNone(history[-2]['cpu'])  # gap marker
        self.assertEqual(len(history), 60)
        self.assertEqual(len(append_history(history, {}, 1)), 1)  # clock reset


def observation(stamp, ticks, *, start=10, pid=42, limited=False):
    return {'rows': [dict(pid=pid, name='worker', state='S', rssBytes=4096,
                          cpuTicks=ticks, startTicks=start, sampledNs=stamp,
                          parentPid=1, threads=2, uid=1000, device=1, inode=2)],
            'skipped': 0, 'limited': limited}


def counters(busy, idle):
    return (busy, 0, 0, idle, 0, 0, 0, 0)


class SamplerTests(unittest.TestCase):
    def setUp(self):
        self.clock = 1.0
        self.snapshots = []
        self.counters = []
        self.scans = self.enterContext(patch.object(resources, '_read_snapshot', side_effect=lambda **kw: self.snapshots.pop(0)))
        self.cpu = self.enterContext(patch.object(resources, 'read_cpu_rows', side_effect=lambda: {'cpu': self.counters.pop(0)}))
        self.sleep = self.enterContext(patch.object(resources.time, 'sleep', side_effect=self.advance))
        self.enterContext(patch.object(resources.time, 'clock_gettime', side_effect=lambda _: self.clock))
        self.enterContext(patch.object(resources.os, 'sysconf', return_value=100))
        self.enterContext(patch.object(resources, '_resource_values', side_effect=lambda cpu, *a, **kw: {'cpuPercent': cpu, 'memory': None, 'gpu': {'devices': []}}))
        self.sampler = resources.ProcessResourceSampler()

    def advance(self, seconds):
        self.clock += seconds

    def initial(self):
        self.snapshots.extend([observation(1_000_000_000, 100), observation(1_350_000_000, 135)])
        self.counters.extend([counters(100, 100), counters(135, 135)])
        first = self.sampler()
        self.assertEqual(first['rows'][0]['cpuPercent'], 100.)
        self.assertEqual(first['resources']['cpuPercent'], 50.)
        self.assertEqual(self.scans.call_count, 2)
        self.sleep.assert_called_once_with(.35)
        return first

    def test_warm_refresh_reuses_baseline_and_preserves_public_contract(self):
        self.initial()
        self.advance(2)
        self.snapshots.append(observation(3_350_000_000, 235))
        self.counters.append(counters(235, 435))
        result = self.sampler()
        self.assertEqual(self.scans.call_count, 3)
        self.sleep.assert_called_once_with(.35)
        self.assertEqual(result['rows'][0]['cpuPercent'], 50.)
        self.assertEqual(result['resources']['cpuPercent'], 25.)
        self.assertEqual(result['identities'][42]['startTicks'], 10)
        self.assertNotIn('cpuTicks', result['rows'][0])
        self.assertNotIn('sampledNs', result['rows'][0])

    def test_stale_or_immediate_refresh_takes_fresh_pair(self):
        self.initial()
        for delay in (0.01, 6):
            self.advance(delay)
            start = round(self.clock*1e9)
            self.snapshots.extend([observation(start, 200), observation(start+350_000_000, 235)])
            self.counters.extend([counters(200, 200), counters(235, 235)])
            result = self.sampler()
            self.assertEqual(result['rows'][0]['cpuPercent'], 100.)
            self.assertEqual(result['resources']['cpuPercent'], 50.)
        self.assertEqual(self.scans.call_count, 6)
        self.assertEqual(self.sleep.call_count, 3)

    def test_suspend_expires_warm_baseline_and_inserts_history_gap(self):
        first = self.initial()
        # BOOTTIME advances through suspend even if the active-time clock does not.
        self.advance(60)
        start = round(self.clock * 1e9)
        self.snapshots.extend([observation(start, 200), observation(start + 350_000_000, 235)])
        self.counters.extend([counters(200, 200), counters(235, 235)])
        with patch.object(resources.time, 'monotonic', return_value=1.35):
            result = self.sampler()
        self.assertEqual(self.scans.call_count, 4)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertEqual(result['rows'][0]['cpuPercent'], 100.)
        history = resources.append_history([], first['resources'], first['resourceStamp'])
        history = resources.append_history(history, result['resources'], result['resourceStamp'])
        self.assertIsNone(history[-2]['cpu'])

    def test_suspend_inside_cold_pair_invalidates_cpu_values(self):
        self.snapshots.extend([observation(1_000_000_000, 100), observation(61_350_000_000, 135)])
        self.counters.extend([counters(100, 100), counters(135, 135)])
        self.sleep.side_effect = lambda seconds: self.advance(seconds + 60)
        result = self.sampler()
        self.assertIsNone(result['rows'][0]['cpuPercent'])
        self.assertIsNone(result['resources']['cpuPercent'])
        self.assertEqual(self.scans.call_count, 2)

    def test_pid_reuse_and_unknown_cpu_are_not_fabricated(self):
        self.initial()
        self.advance(2)
        self.snapshots.append(observation(3_350_000_000, 235, start=11))
        self.counters.append(None)
        result = self.sampler()
        self.assertIsNone(result['rows'][0]['cpuPercent'])
        self.assertIsNone(result['resources']['cpuPercent'])

    def test_reused_pid_with_same_start_tick_and_changed_inode(self):
        self.initial()
        self.advance(2)
        changed = observation(3_350_000_000, 235)
        changed['rows'][0]['inode'] = 99
        self.snapshots.append(changed)
        self.counters.append(counters(235, 435))
        result = self.sampler()
        self.assertIsNone(result['rows'][0]['cpuPercent'])
        self.assertEqual(result['identities'][42]['inode'], 99)

    def test_new_process_is_unknown_until_second_observation(self):
        self.initial()
        self.advance(2)
        self.snapshots.append(observation(3_350_000_000, 235, pid=43))
        self.counters.append(counters(235, 435))
        self.assertIsNone(self.sampler()['rows'][0]['cpuPercent'])
        self.advance(2)
        self.snapshots.append(observation(5_350_000_000, 435, pid=43))
        self.counters.append(counters(435, 635))
        self.assertEqual(self.sampler()['rows'][0]['cpuPercent'], 100.)

    def test_failure_discards_previous_baseline(self):
        self.initial()
        self.advance(2)
        self.counters.append(counters(235, 435))
        with patch.object(resources, '_read_snapshot', side_effect=OSError('fixture failure')):
            with self.assertRaises(OSError):
                self.sampler()
        start = round(self.clock*1e9)
        self.snapshots.extend([observation(start, 300), observation(start+350_000_000, 335)])
        self.counters.extend([counters(300, 300), counters(335, 335)])
        result = self.sampler()
        self.assertEqual(result['rows'][0]['cpuPercent'], 100.)
        self.assertEqual(self.sleep.call_count, 2)

    def test_explicit_gpu_flags_forwarded(self):
        self.initial()
        self.advance(2)
        self.snapshots.append(observation(3_350_000_000, 235))
        self.counters.append(counters(235, 435))
        gpu = {'devices': []}
        with patch.object(resources, 'read_gpus', return_value=gpu) as reader:
            self.sampler(nvidia=True, intel=True)
        reader.assert_called_once_with(nvidia=True, intel=True)
        options = resources._resource_values.call_args.kwargs
        self.assertTrue(options['nvidia'] and options['intel'])
        self.assertIs(options['gpu_future'].result(), gpu)


class ColdGpuSamplerTests(unittest.TestCase):
    def setUp(self):
        import threading
        self.owner = threading.get_ident()
        self.clock = 10.0
        self.gpu_started = threading.Event()
        self.cpu_finished = threading.Event()
        self.gpu_finished = threading.Event()
        self.gpu_threads = []
        self.gpu = {'status': 'ok', 'devices': [{'card': 'card0', 'busyPercent': 12}]}
        self.sampler = resources.ProcessResourceSampler()
        self.scans = self.enterContext(patch.object(resources, '_read_snapshot', side_effect=self.scan))
        self.enterContext(patch.object(resources, 'read_cpu_rows', side_effect=lambda: {'cpu': counters(int(self.clock*100), int(self.clock*100))}))
        self.enterContext(patch.object(resources.time, 'clock_gettime', side_effect=lambda _: self.clock))
        self.sleep = self.enterContext(patch.object(resources.time, 'sleep', side_effect=self.advance))
        self.enterContext(patch.object(resources.os, 'sysconf', return_value=100))
        self.enterContext(patch.object(resources, '_read', return_value='MemTotal: 1024 kB\nMemAvailable: 512 kB\n'))
        self.reader = self.enterContext(patch.object(resources, 'read_gpus', side_effect=self.read_gpu))

    def scan(self, **kwargs):
        import threading
        self.assertEqual(threading.get_ident(), self.owner)
        if self.scans.call_count == 2:
            self.cpu_finished.set()
        return observation(round(self.clock*1e9), round(self.clock*100))

    def advance(self, seconds):
        self.assertTrue(self.gpu_started.wait(2), 'GPU sampling did not start before the CPU interval')
        self.clock += seconds

    def read_gpu(self, *args, **kwargs):
        import threading
        self.gpu_threads.append(threading.get_ident())
        self.gpu_started.set()
        try:
            self.assertTrue(self.cpu_finished.wait(2), 'CPU observation did not finish during GPU sampling')
            return self.gpu
        finally:
            self.gpu_finished.set()

    def test_cold_optional_gpu_overlaps_cpu_interval(self):
        result = self.sampler(intel=True)
        self.assertEqual(self.scans.call_count, 2)
        self.sleep.assert_called_once_with(.35)
        self.assertTrue(self.gpu_finished.is_set())
        self.assertNotEqual(self.gpu_threads, [self.owner])
        self.assertEqual(len(self.gpu_threads), 1)
        self.assertEqual(result['rows'][0]['cpuPercent'], 100.)
        self.assertEqual(result['resources']['cpuPercent'], 50.)
        self.assertEqual(result['resources']['memory']['percent'], 50.)
        self.assertEqual(result['resources']['gpu'], self.gpu)
        self.assertEqual(self.reader.call_args.kwargs, {'nvidia': False, 'intel': True})
        self.assertEqual(result['identities'][42]['startTicks'], 10)

    def test_stale_baseline_overlaps_nvidia_and_failure_preserves_fresh_cpu(self):
        self.sampler._previous = observation(1_000_000_000, 100), {'cpu': counters(100, 100)}, 1.0
        def fail(*args, **kwargs):
            self.read_gpu(*args, **kwargs)
            raise OSError('GPU fixture failure')
        self.reader.side_effect = fail
        result = self.sampler(nvidia=True)
        self.assertEqual(self.scans.call_count, 2)
        self.assertTrue(self.gpu_finished.is_set())
        self.assertIsNotNone(self.sampler._previous)
        self.assertEqual(result['rows'][0]['cpuPercent'], 100.)
        self.assertEqual(result['resources']['cpuPercent'], 50.)
        self.assertEqual(result['resources']['memory']['percent'], 50.)
        self.assertEqual(result['resources']['gpu'], {'status': 'unavailable', 'devices': []})
        self.assertEqual(self.reader.call_args.kwargs, {'nvidia': True, 'intel': False})
        self.clock += 1
        self.reader.side_effect = lambda *args, **kwargs: self.gpu
        result = self.sampler(nvidia=True)
        self.assertEqual(self.scans.call_count, 3)
        self.assertEqual(self.sleep.call_count, 1)
        self.assertEqual(result['resources']['gpu'], self.gpu)
        self.assertEqual(result['rows'][0]['cpuPercent'], 100.)

    def test_optional_gpu_failure_on_warm_and_default_paths(self):
        self.sleep.side_effect = lambda seconds: setattr(self, 'clock', self.clock + seconds)
        self.reader.side_effect = ValueError('GPU fixture failure')
        result = self.sampler()
        self.assertEqual(result['resources']['cpuPercent'], 50.)
        self.assertEqual(result['resources']['gpu'], {'status': 'unavailable', 'devices': []})
        self.clock += 1
        self.reader.side_effect = RuntimeError('GPU fixture failure')
        result = self.sampler(intel=True)
        self.assertEqual(result['rows'][0]['cpuPercent'], 100.)
        self.assertEqual(result['resources']['memory']['percent'], 50.)
        self.assertEqual(result['resources']['gpu'], {'status': 'unavailable', 'devices': []})
        self.assertEqual(self.scans.call_count, 3)
        self.assertEqual(self.sleep.call_count, 1)

    def test_cpu_failure_joins_gpu_and_discards_baseline(self):
        def fail(**kwargs):
            if self.scans.call_count == 2:
                self.cpu_finished.set()
                raise OSError('CPU fixture failure')
            return self.scan(**kwargs)
        self.scans.side_effect = fail
        with self.assertRaisesRegex(OSError, 'CPU fixture failure'):
            self.sampler(intel=True)
        self.assertTrue(self.gpu_finished.is_set())
        self.assertIsNone(self.sampler._previous)

    def prime_warm_baseline(self):
        self.sleep.side_effect = lambda seconds: setattr(self, 'clock', self.clock + seconds)
        self.reader.side_effect = lambda *a, **kw: self.gpu
        self.sampler()
        self.clock += 1
        self.cpu_finished.clear()
        self.scans.reset_mock()
        self.sleep.reset_mock()
        self.reader.reset_mock(side_effect=True)
        self.reader.side_effect = self.read_gpu

    def test_warm_explicit_gpu_overlaps_one_scan_and_keeps_baseline(self):
        self.prime_warm_baseline()

        def scan(**kwargs):
            self.assertEqual(threading.get_ident(), self.owner)
            self.assertTrue(self.gpu_started.wait(1), 'warm GPU read did not overlap process scan')
            self.cpu_finished.set()
            return observation(round(self.clock * 1e9), round(self.clock * 100))

        self.scans.side_effect = scan
        result = self.sampler(nvidia=True)
        self.scans.assert_called_once_with(include_cpu=True)
        self.sleep.assert_not_called()
        self.reader.assert_called_once_with(nvidia=True, intel=False)
        self.assertTrue(self.gpu_finished.is_set())
        self.assertEqual(len(self.gpu_threads), 1)
        self.assertNotEqual(self.gpu_threads[0], self.owner)
        self.assertEqual(result['resources']['gpu'], self.gpu)
        self.assertEqual(result['rows'][0]['cpuPercent'], 100.)
        self.assertEqual(self.sampler._previous[2], self.clock)

    def test_warm_scan_failure_joins_gpu_and_discards_baseline(self):
        self.prime_warm_baseline()

        def fail(**kwargs):
            self.cpu_finished.set()
            raise OSError('warm CPU fixture failure')

        self.scans.side_effect = fail
        with self.assertRaisesRegex(OSError, 'warm CPU fixture failure'):
            self.sampler(intel=True)
        self.assertTrue(self.gpu_finished.is_set())
        self.assertIsNone(self.sampler._previous)
        self.sleep.assert_not_called()

    def test_default_warm_refresh_keeps_gpu_on_sampler_thread(self):
        self.prime_warm_baseline()
        self.reader.side_effect = lambda *a, **kw: (self.gpu_threads.append(threading.get_ident()) or self.gpu)
        with patch.object(resources, 'ThreadPoolExecutor') as pool:
            self.sampler()
        pool.assert_not_called()
        self.assertEqual(self.gpu_threads, [self.owner])
        self.scans.assert_called_once_with(include_cpu=True)
        self.sleep.assert_not_called()


class ResourceDetailTests(unittest.TestCase):
    def test_per_core_and_swap(self):
        from apps.native.process_resources import cpu_core_usage, parse_swap, parse_load
        before = {'cpu0':(10,0,0,90,0,0,0,0), 'cpu1':(10,0,0,90,0,0,0,0)}
        after = {'cpu0':(20,0,0,100,0,0,0,0), 'cpu1':(9,0,0,100,0,0,0,0), 'cpu2':(1,0,0,1,0,0,0,0)}
        self.assertEqual([r['percent'] for r in cpu_core_usage(before, after)], [50.0, None, None])
        self.assertEqual(parse_swap('SwapTotal: 100 kB\nSwapFree: 25 kB')['percent'], 75.0)
        self.assertIsNone(parse_swap('SwapTotal: 0 kB\nSwapFree: 0 kB')['percent'])
        self.assertIsNone(parse_swap('SwapTotal: 10 kB\nSwapFree: 20 kB'))
        self.assertEqual(parse_load('1.23 0.50 0.01 1/50 123'), [1.23,0.5,0.01])
        self.assertIsNone(parse_load('nan 0.00 0.00'))


class CpuRowParsingTests(unittest.TestCase):
    def test_counter_validation_including_guest_fields(self):
        self.assertEqual(parse_cpu('cpu 001 2 3 4 5 6 7 8 9 10'),
                         (1, 2, 3, 4, 5, 6, 7, 8))
        for invalid in ('-1', '+1', '9'*21, '１２', '٠', '²', '1_2'):
            with self.subTest(invalid=invalid):
                self.assertIsNone(parse_cpu('cpu 1 2 3 4 5 6 7 8 9 ' + invalid))

    def test_rows_are_parsed_once_and_preserve_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            text = 'cpu 1 2 3 4\n' + ''.join(
                f'cpu{i} 01 2 3 4 5 6 7 8 9 10\n' for i in range(300))
            (root/'stat').write_text(text, encoding='ascii')
            with patch.object(resources, 'parse_cpu', side_effect=AssertionError('reparse')):
                rows = resources.read_cpu_rows(root)
            self.assertEqual(len(rows), 257)
            self.assertEqual(rows['cpu'], (1, 2, 3, 4, 0, 0, 0, 0))
            self.assertEqual(rows['cpu255'], (1, 2, 3, 4, 5, 6, 7, 8))
            self.assertNotIn('cpu256', rows)

    def test_duplicate_invalid_and_non_cpu_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = root/'stat'
            for line in ('cpu 1 2 3 4\n', 'cpu0 1 2 3 -4\n',
                         'cpu0 1 2 3 4 5 6 7 8 9 x\n'):
                p.write_text('cpu 1 2 3 4\n' + line, encoding='ascii')
                self.assertEqual(resources.read_cpu_rows(root), {})
            p.write_text('cpu 1 2 3 4\nintr 0\ncpu0 1 2 3 4\n', encoding='ascii')
            self.assertEqual(resources.read_cpu_rows(root), {'cpu': (1, 2, 3, 4, 0, 0, 0, 0)})


class MixedVendorResourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'drm'
        self.root.mkdir()
        self.pci = self.root.parent / 'pci'
        self.pci.mkdir()

    def card(self, number, vendor, driver, address):
        card = self.root / f'card{number}'
        card.mkdir()
        device = self.pci / address
        device.mkdir()
        (device / 'vendor').write_text(vendor)
        (device / 'device').write_text('0x1234')
        (device / 'driver').symlink_to('/sys/bus/pci/drivers/' + driver)
        (card / 'device').symlink_to(device)
        return device

    def mixed(self):
        self.card(0, '0x10de', 'nvidia', '0000:01:00.0')
        self.card(1, '0x8086', 'i915', '0000:00:02.0')
        self.card(2, '0x10de', 'nvidia', '0000:03:00.0')

    @staticmethod
    def intel_result():
        return {'engines': [{'name': 'rcs0', 'percent': 17}],
                'vramUsedBytes': None, 'vramTotalBytes': None}

    def test_mixed_queries_overlap_and_keep_pci_mapping(self):
        self.mixed()
        barrier = threading.Barrier(2)
        def nvidia():
            barrier.wait(timeout=1)
            return {'0000:01:00.0': (0, 1024, 2048), '0000:03:00.0': (52, 4096, 8192)}
        def intel(root, card, driver):
            barrier.wait(timeout=1)
            self.assertEqual((root, card, driver), (self.root, 'card1', 'i915'))
            return self.intel_result()
        with patch.object(resources, 'query_nvidia', side_effect=nvidia) as nv, \
                patch.object(resources, 'query_intel', side_effect=intel) as it:
            result = resources.read_gpus(self.root, nvidia=True, intel=True)
        self.assertEqual(result['status'], 'ok')
        rows = result['devices']
        self.assertEqual([r['card'] for r in rows], ['card0', 'card1', 'card2'])
        self.assertEqual([r['busyPercent'] for r in rows], [0, None, 52])
        self.assertEqual([r['vramUsedBytes'] for r in rows], [1024, None, 4096])
        self.assertTrue(rows[1]['intelSampled'])
        self.assertEqual(rows[1]['engines'], self.intel_result()['engines'])
        nv.assert_called_once_with()
        it.assert_called_once_with(self.root, 'card1', 'i915')

    def test_four_intel_cap_and_one_nvidia_query_overlap(self):
        self.card(0, '0x10de', 'nvidia', '0000:01:00.0')
        for i in range(1, 6):
            self.card(i, '0x8086', 'xe', f'0000:0{i+1}:00.0')
        barrier = threading.Barrier(5)
        def nvidia():
            barrier.wait(timeout=1)
            return {}
        def intel(*args):
            barrier.wait(timeout=1)
            return self.intel_result()
        with patch.object(resources, 'query_nvidia', side_effect=nvidia) as nv, \
                patch.object(resources, 'query_intel', side_effect=intel) as it:
            rows = resources.read_gpus(self.root, nvidia=True, intel=True)['devices']
        nv.assert_called_once_with()
        self.assertEqual(it.call_count, 4)
        self.assertEqual([r.get('intelSampled', False) for r in rows], [False, True, True, True, True, False])
        self.assertIsNone(rows[0]['busyPercent'])

    def test_default_and_single_vendor_do_not_create_workers(self):
        self.mixed()
        caller = threading.get_ident()
        def nvidia():
            self.assertEqual(threading.get_ident(), caller)
            return {}
        def intel(*args):
            self.assertEqual(threading.get_ident(), caller)
            return self.intel_result()
        with patch.object(resources, 'query_nvidia', side_effect=nvidia) as nv, \
                patch.object(resources, 'query_intel', side_effect=intel) as it, \
                patch.object(resources, 'ThreadPoolExecutor', side_effect=AssertionError('extra worker')):
            resources.read_gpus(self.root)
            nv.assert_not_called()
            it.assert_not_called()
            resources.read_gpus(self.root, nvidia=True)
            nv.assert_called_once_with()
            it.assert_not_called()
            resources.read_gpus(self.root, intel=True)
            nv.assert_called_once_with()
            it.assert_called_once_with(self.root, 'card1', 'i915')

    def test_replaced_card_does_not_inherit_another_pci_observation(self):
        self.mixed()
        def sample():
            path = self.root / 'card0' / 'device'
            path.unlink()
            path.symlink_to(self.pci / '0000:03:00.0')
            return {'0000:01:00.0': (12, 1024, 2048), '0000:03:00.0': (52, 4096, 8192)}
        with patch.object(resources, 'query_nvidia', side_effect=sample):
            rows = resources.read_gpus(self.root, nvidia=True)['devices']
        self.assertIsNone(rows[0]['busyPercent'])
        self.assertIsNone(rows[0]['vramUsedBytes'])
        self.assertEqual(rows[2]['busyPercent'], 52)

    def test_failure_joins_other_vendor_and_preserves_inventory(self):
        self.mixed()
        for failing in ('nvidia', 'intel'):
            with self.subTest(failing=failing):
                barrier = threading.Barrier(2)
                completed = threading.Event()
                def sample(vendor, result):
                    barrier.wait(timeout=1)
                    if vendor == failing:
                        raise OSError('fixture failure')
                    time.sleep(.02)
                    completed.set()
                    return result
                with patch.object(resources, 'query_nvidia', side_effect=lambda: sample('nvidia', {})), \
                        patch.object(resources, 'query_intel', side_effect=lambda *args: sample('intel', self.intel_result())):
                    result = resources.read_gpus(self.root, nvidia=True, intel=True)
                self.assertTrue(completed.is_set())
                self.assertEqual(result['status'], 'ok')
                self.assertEqual(len(result['devices']), 3)
                self.assertEqual(result['devices'][1].get('intelSampled', False), failing != 'intel')

    def test_rebound_card_does_not_receive_nvidia_observation(self):
        device = self.card(0, '0x10de', 'nvidia', '0000:01:00.0')
        self.card(1, '0x10de', 'nvidia', '0000:03:00.0')

        def sample():
            (device / 'driver').unlink()
            (device / 'driver').symlink_to('/sys/bus/pci/drivers/nouveau')
            return {'0000:01:00.0': (12, 1024, 2048), '0000:03:00.0': (52, 4096, 8192)}

        with patch.object(resources, 'query_nvidia', side_effect=sample):
            rows = resources.read_gpus(self.root, nvidia=True)['devices']
        self.assertIsNone(rows[0]['busyPercent'])
        self.assertIsNone(rows[0]['vramUsedBytes'])
        self.assertIsNone(rows[0]['vramTotalBytes'])
        self.assertEqual(rows[1]['busyPercent'], 52)


class FullColdOverlapTests(unittest.TestCase):
    def test_gpu_starts_before_first_process_scan_and_joins(self):
        started = threading.Event()
        second = threading.Event()
        done = threading.Event()
        owner = threading.get_ident()
        scans = []
        def gpu(**kwargs):
            self.assertNotEqual(threading.get_ident(), owner)
            started.set()
            try:
                self.assertTrue(second.wait(2))
                return {'status': 'ok', 'devices': []}
            finally:
                done.set()
        def scan(**kwargs):
            self.assertEqual(threading.get_ident(), owner)
            scans.append(kwargs)
            if len(scans) == 1:
                self.assertTrue(started.wait(.5), 'GPU did not start before initial CPU scan')
            else:
                second.set()
            return {'rows': [], 'skipped': 0, 'limited': False}
        def values(cpu, **kwargs):
            return {'cpuPercent': cpu, 'gpu': kwargs['gpu_future'].result()}
        with patch.object(resources, 'read_gpus', gpu), \
             patch.object(resources, '_read_snapshot', scan), \
             patch.object(resources, 'read_cpu_rows', return_value={}), \
             patch.object(resources, 'combine_process_samples', return_value={'rows': []}), \
             patch.object(resources, 'cpu_usage', return_value=None), \
             patch.object(resources, 'cpu_core_usage', return_value=[]), \
             patch.object(resources, '_resource_values', values):
            result = resources.ProcessResourceSampler()(intel=True)
        self.assertEqual(len(scans), 2)
        self.assertTrue(done.is_set())
        self.assertEqual(result['resources']['gpu']['status'], 'ok')

    def test_first_scan_failure_joins_gpu_and_discards_baseline(self):
        completed = threading.Event()
        def gpu(**kwargs):
            completed.set()
            return {'devices': []}
        sampler = resources.ProcessResourceSampler()
        sampler._previous = ({}, {}, resources.resource_clock() - 6)
        with patch.object(resources, 'read_gpus', gpu), \
             patch.object(resources, 'read_cpu_rows', return_value={}), \
             patch.object(resources, '_read_snapshot', side_effect=OSError('first scan failed')):
            with self.assertRaisesRegex(OSError, 'first scan failed'):
                sampler(nvidia=True)
        self.assertTrue(completed.is_set())
        self.assertIsNone(sampler._previous)

    def test_default_path_has_no_extra_worker(self):
        sampler = resources.ProcessResourceSampler()
        with patch.object(resources, 'ThreadPoolExecutor', side_effect=AssertionError('unexpected worker')), \
             patch.object(resources, 'read_cpu_rows', return_value={}), \
             patch.object(resources, '_read_snapshot', return_value={}), \
             patch.object(resources.time, 'sleep') as sleep, \
             patch.object(sampler, '_finish_sample', return_value={'ok':True}):
            self.assertEqual(sampler(), {'ok':True})
        sleep.assert_called_once_with(.35)

class CpuReadBoundaryTests(unittest.TestCase):
    def simulate(self, delays, steps=1):
        now = [10.]
        count = [0]
        scans = []
        results = []
        sampler = resources.ProcessResourceSampler()

        def cpu():
            i = count[0]
            count[0] += 1
            now[0] += delays[i] if i < len(delays) else 0
            return dict.fromkeys(('cpu', 'cpu0'), (100+10*i,0,0,100+10*i,0,0,0,0))

        def scan(**kwargs):
            scans.append(now[0])
            return observation(round(now[0]*1e9), 100+len(scans)*10)

        with patch.object(resources, 'resource_clock', side_effect=lambda: now[0]), \
             patch.object(resources, 'read_cpu_rows', side_effect=cpu), \
             patch.object(resources, '_read_snapshot', side_effect=scan), \
             patch.object(resources, '_resource_values', side_effect=lambda cpu, **kwargs: {
                 'cpuPercent': cpu, 'memory': {'percent': 25}, 'gpu': {'status':'ok'}}), \
             patch.object(resources.time, 'sleep', side_effect=lambda sec: now.__setitem__(0, now[0]+sec)):
            for _ in range(steps):
                results.append(sampler())
                now[0] += 1
        return results, scans

    def test_second_read_stall_invalidates_only_cpu_counters(self):
        results, _ = self.simulate([0, 6])
        result = results[0]
        self.assertIsNone(result['resources']['cpuPercent'])
        self.assertEqual(result['resources']['cores'], [{'name':'cpu0','percent':None}])
        self.assertEqual(result['resources']['memory'], {'percent':25})
        self.assertEqual(result['resources']['gpu'], {'status':'ok'})
        self.assertEqual(result['identities'][42]['startTicks'], 10)

    def test_clock_regression_is_not_a_warm_cpu_baseline(self):
        results, scans = self.simulate([0, -.1], 3)
        self.assertEqual([r['resources']['cpuPercent'] for r in results], [None,None,50.0])
        # Process snapshots remain reusable even if CPU counters are invalid.
        self.assertEqual(len(scans), 4)

    def test_combined_read_budget_includes_final_read(self):
        results, _ = self.simulate([2, 3])
        self.assertIsNone(results[0]['resources']['cpuPercent'])

    def test_normal_warm_reuse_unchanged(self):
        results, scans = self.simulate([0, 0, 0], 2)
        self.assertEqual([r['resources']['cpuPercent'] for r in results], [50.0,50.0])
        self.assertEqual(len(scans), 3)

    def test_first_read_regression_discards_cpu_baseline(self):
        results, _ = self.simulate([-.1, 0])
        self.assertIsNone(results[0]['resources']['cpuPercent'])
        self.assertEqual(results[0]['resources']['cores'], [{'name':'cpu0','percent':None}])

