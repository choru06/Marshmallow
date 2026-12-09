"""Real sysfs-shaped fixtures, fault injection at optional GPU reader boundary."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native import process_resources as resources


class GPUIsolationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/'drm'
        self.root.mkdir()
        self.pci = self.root.parent/'pci'
        self.pci.mkdir()

    def card(self, number, vendor, driver, address):
        card = self.root/f'card{number}'
        card.mkdir()
        device = self.pci/address
        device.mkdir()
        (device/'vendor').write_text(vendor)
        (device/'device').write_text('0x1234')
        (device/'driver').symlink_to('/sys/bus/pci/drivers/'+driver)
        (card/'device').symlink_to(device)
        return device

    def fixture(self):
        self.card(0, '0x10de', 'nvidia', '0000:01:00.0')
        self.card(1, '0x8086', 'i915', '0000:00:02.0')
        self.card(2, '0x8086', 'xe', '0000:03:00.0')
        amd = self.card(3, '0x1002', 'amdgpu', '0000:04:00.0')
        (amd/'gpu_busy_percent').write_text('42')

    def intel(self, *args):
        return {'engines':[{'name':'rcs0','percent':17}],
                'vramUsedBytes':None, 'vramTotalBytes':None}

    def test_mixed_failure(self):
        self.fixture()
        for failure in (OSError, ValueError, RuntimeError):
            for target in ('nvidia','card1','card2'):
                with self.subTest(failure=failure,target=target):
                    barrier = threading.Barrier(3)
                    completed = []
                    def sample(which,result):
                        barrier.wait(timeout=2)
                        if which == target:
                            raise failure('fixture')
                        completed.append(which)
                        return result
                    with patch.object(resources,'query_nvidia',side_effect=lambda:sample('nvidia',{'0000:01:00.0':(23,10,20)})), \
                         patch.object(resources,'query_intel',side_effect=lambda r,c,d:sample(c,self.intel())):
                        rows = resources.read_gpus(self.root,nvidia=True,intel=True)['devices']
                    self.assertEqual(len(completed),2)
                    self.assertEqual(rows[3]['busyPercent'],42)
                    self.assertEqual(rows[0]['busyPercent'],None if target=='nvidia' else 23)
                    for i in (1,2):
                        self.assertEqual(rows[i].get('intelSampled',False),target!=f'card{i}')

    def test_replacement(self):
        self.fixture()
        device = self.pci/'0000:00:02.0'
        original = self.root/'card1'/'device'
        replacement = self.pci/'0000:05:00.0'
        replacement.mkdir()
        (replacement/'vendor').write_text('0x8086')
        (replacement/'device').write_text('0x1234')
        (replacement/'driver').symlink_to('/sys/bus/pci/drivers/i915')
        for change in ('replace','rebind'):
            with self.subTest(change=change):
                def intel(root,card,driver):
                    if card=='card1':
                        if change=='replace':
                            original.unlink()
                            original.symlink_to(replacement)
                        else:
                            (device/'driver').unlink()
                            (device/'driver').symlink_to('/sys/bus/pci/drivers/xe')
                    return self.intel()
                try:
                    with patch.object(resources,'query_intel',side_effect=intel):
                        rows = resources.read_gpus(self.root,intel=True)['devices']
                    self.assertNotIn('intelSampled',rows[1])
                    self.assertTrue(rows[2]['intelSampled'])
                    self.assertEqual(rows[3]['busyPercent'],42)
                finally:
                    original.unlink()
                    original.symlink_to(device)
                    (device/'driver').unlink()
                    (device/'driver').symlink_to('/sys/bus/pci/drivers/i915')

    def test_single_failure_and_no_worker(self):
        self.card(0,'0x8086','i915','0000:00:02.0')
        with patch.object(resources,'query_intel',side_effect=OSError('fixture')), \
             patch.object(resources,'ThreadPoolExecutor',side_effect=AssertionError('extra worker')):
            result = resources.read_gpus(self.root,intel=True)
        self.assertEqual(result['status'],'ok')
        self.assertNotIn('intelSampled',result['devices'][0])
        self.assertIsNone(result['devices'][0]['vramUsedBytes'])

    def test_unexpected_error_propagates(self):
        self.fixture()
        with patch.object(resources,'query_intel',side_effect=TypeError('bug')):
            with self.assertRaisesRegex(TypeError,'bug'):
                resources.read_gpus(self.root,intel=True)

    def test_success_contract(self):
        self.fixture()
        with patch.object(resources,'query_intel',side_effect=self.intel), \
             patch.object(resources,'query_nvidia',return_value={'0000:01:00.0':(23,10,20)}):
            rows = resources.read_gpus(self.root,intel=True,nvidia=True)['devices']
        self.assertEqual([r['card'] for r in rows],['card0','card1','card2','card3'])
        self.assertEqual([r['busyPercent'] for r in rows],[23,None,None,42])
        self.assertEqual([r.get('intelSampled',False) for r in rows],[False,True,True,False])


if __name__=='__main__':
    unittest.main()
