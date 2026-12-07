import tempfile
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
        self.cpu = self.enterContext(patch.object(resources, 'read_cpu', side_effect=lambda: self.counters.pop(0)))
        self.sleep = self.enterContext(patch.object(resources.time, 'sleep', side_effect=self.advance))
        self.enterContext(patch.object(resources.time, 'monotonic', side_effect=lambda: self.clock))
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
        self.assertEqual((options['nvidia'], options['intel']), (True, True))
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
        self.enterContext(patch.object(resources, 'read_cpu', side_effect=lambda: counters(int(self.clock*100), int(self.clock*100))))
        self.enterContext(patch.object(resources.time, 'monotonic', side_effect=lambda: self.clock))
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

    def test_stale_baseline_overlaps_nvidia_and_failure_discards_it(self):
        self.sampler._previous = observation(1_000_000_000, 100), counters(100, 100), 1.0
        def fail(*args, **kwargs):
            self.read_gpu(*args, **kwargs)
            raise OSError('GPU fixture failure')
        self.reader.side_effect = fail
        with self.assertRaisesRegex(OSError, 'GPU fixture failure'):
            self.sampler(nvidia=True)
        self.assertEqual(self.scans.call_count, 2)
        self.assertTrue(self.gpu_finished.is_set())
        self.assertIsNone(self.sampler._previous)
        self.assertEqual(self.reader.call_args.kwargs, {'nvidia': True, 'intel': False})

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

    def test_default_path_stays_on_sampler_thread_and_warm_explicit_read_moves_off_it(self):
        import threading
        self.sleep.side_effect = lambda seconds: setattr(self, 'clock', self.clock + seconds)
        self.reader.side_effect = lambda *a, **kw: (self.gpu_threads.append(threading.get_ident()) or self.gpu)
        self.sampler()
        self.clock += 1
        self.sampler(nvidia=True)
        self.assertEqual(len(self.gpu_threads), 2)
        self.assertEqual(self.gpu_threads[0], self.owner)
        self.assertNotEqual(self.gpu_threads[1], self.owner)
        self.assertEqual(self.scans.call_count, 3)
        self.sleep.assert_called_once_with(.35)


class WarmGpuSamplerTests(unittest.TestCase):
    def setUp(self):
        import threading
        self.owner = threading.get_ident()
        self.gpu_started = threading.Event()
        self.cpu_finished = threading.Event()
        self.gpu_finished = threading.Event()
        self.sampler = resources.ProcessResourceSampler()
        self.sampler._previous = observation(1_000_000_000, 100), counters(100, 100), 1.0
        self.enterContext(patch.object(resources.time, 'monotonic', return_value=3.0))
        self.sleep = self.enterContext(patch.object(resources.time, 'sleep'))
        self.enterContext(patch.object(resources.os, 'sysconf', return_value=100))
        self.enterContext(patch.object(resources, 'read_cpu', return_value=counters(200, 200)))
        self.enterContext(patch.object(resources, '_read', return_value='MemTotal: 1024 kB\nMemAvailable: 512 kB\n'))
        self.scan = self.enterContext(patch.object(resources, '_read_snapshot', side_effect=self.read_processes))
        self.reader = self.enterContext(patch.object(resources, 'read_gpus', side_effect=self.read_gpu))

    def read_processes(self, **kwargs):
        import threading
        self.assertEqual(threading.get_ident(), self.owner)
        self.assertTrue(self.gpu_started.wait(2), 'GPU read did not start before process scan finished')
        self.cpu_finished.set()
        return observation(3_000_000_000, 200)

    def read_gpu(self, *args, **kwargs):
        import threading
        self.assertNotEqual(threading.get_ident(), self.owner)
        self.gpu_started.set()
        try:
            self.assertTrue(self.cpu_finished.wait(2), 'process scan did not overlap GPU read')
            return {'status': 'ok', 'devices': [{'card': 'card0', 'busyPercent': 12}]}
        finally:
            self.gpu_finished.set()

    def test_warm_optional_gpu_overlaps_process_scan(self):
        result = self.sampler(intel=True)
        self.scan.assert_called_once_with(include_cpu=True)
        self.sleep.assert_not_called()
        self.reader.assert_called_once_with(nvidia=False, intel=True)
        self.assertTrue(self.gpu_finished.is_set())
        self.assertEqual(result['rows'][0]['cpuPercent'], 50.)
        self.assertEqual(result['resources']['cpuPercent'], 50.)
        self.assertEqual(result['resources']['memory']['percent'], 50.)
        self.assertEqual(result['resources']['gpu']['devices'][0]['busyPercent'], 12)
        self.assertEqual(result['identities'][42]['startTicks'], 10)
        self.assertEqual(self.sampler._previous[2], 3.0)

    def test_warm_scan_failure_joins_gpu_and_discards_baseline(self):
        def fail(**kwargs):
            self.read_processes(**kwargs)
            raise OSError('process fixture failure')
        self.scan.side_effect = fail
        with self.assertRaisesRegex(OSError, 'process fixture failure'):
            self.sampler(nvidia=True)
        self.assertTrue(self.gpu_finished.is_set())
        self.assertIsNone(self.sampler._previous)

    def test_warm_gpu_failure_discards_baseline(self):
        def fail(*args, **kwargs):
            self.read_gpu(*args, **kwargs)
            raise OSError('GPU fixture failure')
        self.reader.side_effect = fail
        with self.assertRaisesRegex(OSError, 'GPU fixture failure'):
            self.sampler(nvidia=True)
        self.scan.assert_called_once_with(include_cpu=True)
        self.assertIsNone(self.sampler._previous)

    def test_default_warm_scan_stays_on_sampler_thread(self):
        import threading
        self.scan.side_effect = lambda **kw: observation(3_000_000_000, 200)
        threads = []
        self.reader.side_effect = lambda *a, **kw: (threads.append(threading.get_ident()) or {'devices': []})
        with patch.object(resources, 'ThreadPoolExecutor') as pool:
            self.sampler()
        pool.assert_not_called()
        self.assertEqual(threads, [self.owner])
        self.sleep.assert_not_called()
