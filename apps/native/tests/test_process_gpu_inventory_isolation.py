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


    def test_inventory_first_worker_start_failure_preserves_direct_metrics(self):
        self.fixture()
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('no thread')), \
             patch.object(resources, 'query_nvidia') as nvidia, \
             patch.object(resources, 'query_intel') as intel:
            result = resources.read_gpus(self.root, nvidia=True, intel=True)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual([r['busyPercent'] for r in result['devices']], [None, None, None, 42])
        self.assertFalse(any(r.get('intelSampled') for r in result['devices']))
        nvidia.assert_not_called()
        intel.assert_not_called()

    def test_partial_worker_start_failure_never_runs_unowned_provider(self):
        self.fixture()
        real_start = threading.Thread.start
        started, release = threading.Event(), threading.Event()
        attempts = []

        def start(thread):
            attempts.append(thread)
            if len(attempts) == 1:
                return real_start(thread)
            try:
                self.assertTrue(started.wait(2))
                raise RuntimeError('no additional thread')
            finally:
                release.set()

        def nvidia():
            started.set()
            self.assertTrue(release.wait(2))
            return {'0000:01:00.0': (23, 10, 20)}

        with patch.object(threading.Thread, 'start', start), \
             patch.object(resources, 'query_nvidia', side_effect=nvidia), \
             patch.object(resources, 'query_intel', side_effect=self.intel) as intel:
            result = resources.read_gpus(self.root, nvidia=True, intel=True)
        self.assertEqual(len(attempts), 2)
        self.assertEqual([r['busyPercent'] for r in result['devices']], [23, None, None, 42])
        self.assertFalse(any(r.get('intelSampled') for r in result['devices']))
        intel.assert_not_called()

    def test_sampler_start_failure_keeps_cpu_baseline_and_direct_inventory(self):
        self.fixture()
        sampler = resources.ProcessResourceSampler()
        before, after = {'before': True}, {'after': True}
        cpu_before = {'cpu': (1, 0, 0, 3, 0, 0, 0, 0)}
        cpu_after = {'cpu': (3, 0, 0, 5, 0, 0, 0, 0)}
        sampler._previous = before, cpu_before, 10.0
        read = resources._read
        read_gpus = resources.read_gpus

        def fixture_read(path, limit):
            if path == Path('/proc/meminfo'):
                return 'MemTotal: 100 kB\nMemAvailable: 50 kB\n'
            if path == Path('/proc/loadavg'):
                return '0.10 0.20 0.30 1/1 1'
            return read(path, limit)

        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('no thread')), \
             patch.object(resources, 'resource_clock', side_effect=[10.5, 10.6, 10.6, 10.7]), \
             patch.object(resources, 'read_cpu_rows', return_value=cpu_after), \
             patch.object(resources, '_read_snapshot', return_value=after), \
             patch.object(resources, 'combine_process_samples', return_value={'rows': ['fresh']}) as combine, \
             patch.object(resources, '_read', side_effect=fixture_read), \
             patch.object(resources, 'read_gpus', side_effect=lambda *a, **kw: read_gpus(self.root, **kw)) as gpu, \
             patch.object(resources, 'query_nvidia') as nvidia, \
             patch.object(resources, 'query_intel') as intel:
            result = sampler(nvidia=True, intel=True)
        self.assertEqual(result['rows'], ['fresh'])
        self.assertEqual(result['resources']['cpuPercent'], 50.0)
        self.assertEqual(result['resources']['memory']['percent'], 50.0)
        self.assertEqual(result['resources']['gpu']['devices'][3]['busyPercent'], 42)
        self.assertEqual(sampler._previous, (after, cpu_after, 10.6))
        self.assertIs(combine.call_args.args[0], before)
        self.assertIs(combine.call_args.args[1], after)
        gpu.assert_called_once_with(Path('/sys/class/drm'), nvidia=False, intel=False)
        nvidia.assert_not_called()
        intel.assert_not_called()


if __name__=='__main__':
    unittest.main()
