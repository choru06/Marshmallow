import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.process_gpu import pci_key, parse_nvidia, query_nvidia
from apps.native.process_resources import read_gpus


class GpuTests(unittest.TestCase):
    def test_pci_and_metrics(self):
        self.assertEqual(pci_key('00000000:0A:00.0'), '0000:0a:00.0')
        self.assertIsNone(pci_key('00010000:0a:00.0'))
        self.assertIsNone(pci_key('0000:0a:ff.0'))
        self.assertEqual(parse_nvidia('00000000:0A:00.0, 0, 512, 8192'),
                         {'0000:0a:00.0': (0, 512*1048576, 8192*1048576)})

    def test_unknown_and_duplicate(self):
        self.assertEqual(parse_nvidia('0000:01:00.0, 101, 2, 1'), {'0000:01:00.0': (None,None,None)})
        self.assertEqual(parse_nvidia('0000:01:00.0, N/A, N/A, N/A'), {'0000:01:00.0': (None,None,None)})
        self.assertEqual(parse_nvidia('0000:01:00.0, 0, 0, 1\n00000000:01:00.0, 2, 0, 1'), {})
        self.assertEqual(parse_nvidia('x'*8193), {})

    def test_malformed_duplicate_invalidates_only_its_canonical_pci_device(self):
        valid = '0000:0a:00.0, 42, 1, 2'
        other = '0000:0a:00.1, 12, 1, 2'
        for malformed in ('00000000:0A:00.0', '00000000:0A:00.0, 5',
                          '00000000:0A:00.0, 5, 1, 2, extra'):
            for rows in ((valid, malformed, other), (malformed, valid, other),
                         (valid, malformed, valid, other)):
                with self.subTest(rows=rows):
                    self.assertEqual(parse_nvidia('\n'.join(rows)),
                                     {'0000:0a:00.1': (12, 1048576, 2097152)})

    def test_optional_query_and_pci_join(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i, bdf in enumerate(('0000:01:00.0', '0000:02:00.0')):
                dev = root/bdf; dev.mkdir()
                card = root/f'card{i}'; card.mkdir()
                (card/'device').symlink_to(dev)
                (dev/'vendor').write_text('0x10de')
                (dev/'driver').symlink_to('/sys/bus/pci/drivers/nvidia')
            with patch('apps.native.process_resources.query_nvidia', return_value={'0000:02:00.0':(44,1,2)}) as query:
                self.assertIsNone(read_gpus(root)['devices'][1]['busyPercent'])
                query.assert_not_called()
                result = read_gpus(root, nvidia=True)['devices']
                query.assert_called_once()
                self.assertIsNone(result[0]['busyPercent'])
                self.assertEqual(result[1]['busyPercent'], 44)

    def test_intel_frequency_not_utilization(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i, driver in enumerate(('i915','xe')):
                card = root/f'card{i}'; dev = card/'device'; dev.mkdir(parents=True)
                (dev/'vendor').write_text('0x8086')
                (dev/'driver').symlink_to('/sys/bus/pci/drivers/'+driver)
                path = card/'gt'/'gt0'/'rps_act_freq_mhz' if i == 0 else dev/'tile0'/'gt0'/'freq0'/'act_freq'
                path.parent.mkdir(parents=True)
                path.write_text('800')
            for row in read_gpus(root)['devices']:
                self.assertEqual(row['clockMHz'], 800)
                self.assertIsNone(row['busyPercent'])
                self.assertIsNone(row['vramTotalBytes'])

    def test_absent_binary(self):
        with patch('apps.native.process_gpu.SMI', Path('/nonexistent/mallow-test-nvidia-smi')):
            self.assertEqual(query_nvidia(), {})
