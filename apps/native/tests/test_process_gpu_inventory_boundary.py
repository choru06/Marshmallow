"""Direct and optional GPU measurements must belong to the same inventory."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import process_resources as core


class InventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'drm'
        self.root.mkdir()
        self.pci = self.root.parent / 'pci'
        self.pci.mkdir()

    def device(self, name, vendor, driver, busy=42):
        dev = self.pci / name
        dev.mkdir()
        (dev / 'vendor').write_text(vendor)
        (dev / 'device').write_text('0x1234')
        (dev / 'driver').symlink_to('/sys/bus/pci/drivers/' + driver)
        if driver == 'amdgpu':
            for key, value in (('gpu_busy_percent', busy), ('mem_info_vram_used', busy * 2),
                               ('mem_info_vram_total', 1000)):
                (dev / key).write_text(str(value))
        return dev

    def card(self, number, device):
        card = self.root / f'card{number}'
        card.mkdir()
        (card / 'device').symlink_to(device)
        return card

    def replace(self, card, device):
        link = card / 'device'
        link.unlink()
        link.symlink_to(device)

    def no_metrics(self, row):
        for key in ('clockMHz', 'busyPercent', 'vramUsedBytes', 'vramTotalBytes'):
            self.assertIsNone(row[key])
        self.assertNotIn('intelSampled', row)

    def test_amd_mixed_sample(self):
        a = self.device('a', '0x1002', 'amdgpu')
        b = self.device('b', '0x1002', 'amdgpu', 55)
        card = self.card(0, a)
        self.card(1, b)
        real = core._number

        def read(path, limit):
            value = real(path, limit)
            if path == card / 'device' / 'gpu_busy_percent':
                self.replace(card, b)
            return value

        with patch.object(core, '_number', side_effect=read):
            rows = core.read_gpus(self.root)['devices']
        self.no_metrics(rows[0])
        self.assertEqual(rows[1]['busyPercent'], 55)
        self.assertEqual(core.read_gpus(self.root)['devices'][0]['busyPercent'], 55)

    def test_intel_rebind_and_late_amd_replacement(self):
        a = self.device('a', '0x1002', 'amdgpu')
        b = self.device('b', '0x1002', 'amdgpu', 55)
        card = self.card(0, a)
        intel = self.device('intel', '0x8086', 'i915')
        i = self.card(1, intel)
        (i / 'gt_act_freq_mhz').write_text('800')

        def read(*args):
            self.replace(card, b)
            (intel / 'driver').unlink()
            (intel / 'driver').symlink_to('/sys/bus/pci/drivers/xe')
            return {'engines': [{'name': 'rcs0', 'percent': 15}]}

        with patch.object(core, 'query_intel', side_effect=read):
            rows = core.read_gpus(self.root, intel=True)['devices']
        self.no_metrics(rows[0])
        self.no_metrics(rows[1])
        self.assertNotIn('engines', rows[1])

    def test_metadata_changed_without_inode_change(self):
        a = self.device('a', '0x1002', 'amdgpu')
        card = self.card(0, a)
        real = core._number

        def read(path, limit):
            value = real(path, limit)
            if path == card / 'device' / 'gpu_busy_percent':
                (a / 'device').write_text('0x4321')
            return value

        with patch.object(core, '_number', side_effect=read):
            rows = core.read_gpus(self.root)['devices']
        self.no_metrics(rows[0])
        self.assertEqual(core.read_gpus(self.root)['devices'][0]['device'], '0x4321')

    def test_same_driver_rebind_and_same_pci_card_replacement(self):
        a = self.device('a', '0x1002', 'amdgpu')
        card = self.card(0, a)
        real = core._number
        for mode in ('driver', 'card'):
            with self.subTest(mode=mode):
                def read(path, limit):
                    result = real(path, limit)
                    if path == card / 'device' / 'gpu_busy_percent':
                        if mode == 'driver':
                            before = (a / 'driver').lstat()
                            # Keep the old inode allocated: immediate unlink /
                            # recreate can reuse both inode and ctime in WSL.
                            (a / 'driver').rename(a / 'retired-driver')
                            (a / 'driver').symlink_to('/sys/bus/pci/drivers/amdgpu')
                            after = (a / 'driver').lstat()
                            self.assertNotEqual((before.st_ino, before.st_ctime_ns),
                                                (after.st_ino, after.st_ctime_ns))
                        else:
                            card.rename(card.with_name('retired-card'))
                            card.mkdir()
                            (card / 'device').symlink_to(a)
                    return result

                with patch.object(core, '_number', side_effect=read):
                    rows = core.read_gpus(self.root)['devices']
                self.no_metrics(rows[0])
                self.assertEqual(core.read_gpus(self.root)['devices'][0]['busyPercent'], 42)

    def test_stable_optional_and_direct_metrics(self):
        a = self.device('a', '0x1002', 'amdgpu', 0)
        self.card(0, a)
        intel = self.device('intel', '0x8086', 'i915')
        i = self.card(1, intel)
        (i / 'gt_act_freq_mhz').write_text('800')
        with patch.object(core, 'query_intel', return_value={'engines': [{'name': 'rcs0', 'percent': 15}]}):
            rows = core.read_gpus(self.root, intel=True)['devices']
        self.assertEqual(rows[0]['busyPercent'], 0)
        self.assertEqual(rows[0]['vramUsedBytes'], 0)
        self.assertEqual(rows[1]['clockMHz'], 800)
        self.assertTrue(rows[1]['intelSampled'])
        self.assertEqual(rows[1]['engines'][0]['percent'], 15)
