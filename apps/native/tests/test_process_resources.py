import tempfile
import unittest
from pathlib import Path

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
