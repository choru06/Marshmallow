import os
import struct
from contextlib import ExitStack
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native import process_intel as intel
from apps.native.process_intel import (parse_regions, parse_xe_engines, engine_percent,
                                       pmu_specs, query_intel)


def region(driver, kind, instance, total, value):
    return struct.pack('=HHIQQ', kind, instance, 0, total, value)+bytes(64)


def regions(driver, *rows):
    return struct.pack('=I', len(rows))+bytes(12 if driver=='i915' else 4)+b''.join(rows)


class IntelTests(unittest.TestCase):
    def test_regions_i915(self):
        blob=regions('i915',region('i915',0,0,100,0),region('i915',1,0,200,150))
        self.assertEqual(parse_regions(blob,'i915'),(50,200))
        self.assertEqual(parse_regions(regions('i915',region('i915',1,0,200,200)),'i915'),(None,200))

    def test_regions_xe(self):
        self.assertEqual(parse_regions(regions('xe',region('xe',1,1,100,20),region('xe',1,2,200,30)),'xe'),(50,300))
        self.assertEqual(parse_regions(regions('xe',region('xe',1,1,100,0)),'xe'),(None,100))
        self.assertEqual(parse_regions(regions('xe',region('xe',0,0,100,20)),'xe'),(None,None))

    def test_invalid_regions(self):
        for blob in (b'',regions('xe',region('xe',1,1,100,101)),regions('xe',region('xe',1,1,100,1),region('xe',1,1,100,1)),regions('xe',region('xe',2,0,100,1)),regions('xe',region('xe',1,1,100,1))[:-1]):
            self.assertEqual(parse_regions(blob,'xe'),(None,None))

    def test_xe_engines(self):
        row=struct.pack('=HHHH',4,1,2,0)+bytes(24)
        blob=struct.pack('=II',1,0)+row
        self.assertEqual(parse_xe_engines(blob),[(4,1,2)])
        self.assertEqual(parse_xe_engines(blob[:-1]),[])
        self.assertEqual(parse_xe_engines(struct.pack('=II',2,0)+row*2),[])

    def test_engine_percent(self):
        self.assertEqual(engine_percent((10,100,100),(30,200,200),False),20.)
        self.assertEqual(engine_percent((10,100,100),(10,200,200),False),0.)
        self.assertIsNone(engine_percent((10,100,100),(30,200,190),False))
        self.assertIsNone(engine_percent((30,100,100),(10,200,200),False))
        self.assertEqual(engine_percent((10,100,100,100),(30,200,200,140),True),50.)
        self.assertIsNone(engine_percent((10,100,100,100),(30,200,200,110),True))

    def test_i915_specs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'events').mkdir()
            (root/'events/rcs0-busy').write_text('config=0x0\n')
            (root/'events/rcs0-busy.unit').write_text('ns\n')
            (root/'events/bcs0-busy').write_text('config=0x100\n')
            (root/'events/bcs0-busy.unit').write_text('MHz\n')
            self.assertEqual(pmu_specs(root,'i915',[]),[('rcs0',0,None)])

    def test_xe_specs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'events').mkdir(); (root/'format').mkdir()
            for key,value in {'event':'config:0-11','gt':'config:60-63','engine_class':'config:20-27','engine_instance':'config:12-19'}.items():
                (root/'format'/key).write_text(value)
            for name,value in [('engine-active-ticks','event=0x2'),('engine-total-ticks','event=0x3')]:
                (root/'events'/name).write_text(value)
            mask=(2<<60)|(4<<20)|(1<<12)
            self.assertEqual(pmu_specs(root,'xe',[(4,1,2)]),[('gt2/ccs1',mask|2,mask|3)])
            (root/'format/gt').write_text('config:10-12')
            self.assertEqual(pmu_specs(root,'xe',[(4,1,2)]),[])

    def test_missing_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=query_intel(Path(tmp),'card0','xe')
            self.assertEqual(result,{'engines':[],'vramUsedBytes':None,'vramTotalBytes':None})

    def test_explicit_only(self):
        from apps.native.process_resources import read_gpus
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for i in range(5):
                dev=root/f'card{i}'/'device';dev.mkdir(parents=True)
                (dev/'vendor').write_text('0x8086')
                (dev/'driver').symlink_to('/drivers/i915')
            sample={'engines':[{'name':'rcs0','percent':0.0}],'vramUsedBytes':None,'vramTotalBytes':100}
            with patch('apps.native.process_resources.query_intel',return_value=sample) as query:
                self.assertFalse(any('intelSampled' in r for r in read_gpus(root)['devices']))
                query.assert_not_called()
                got=read_gpus(root,intel=True)['devices']
                self.assertEqual(query.call_count,4)
                self.assertEqual(got[0]['engines'],sample['engines'])
                self.assertIsNone(got[0]['busyPercent'])
                self.assertNotIn('intelSampled',got[4])


class IntelObservationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pmu = self.root / 'pmu'
        self.pmu.mkdir()
        (self.pmu / 'type').write_text('12')
        (self.pmu / 'cpumask').write_text('0')
        (self.pmu / 'events').mkdir()
        (self.pmu / 'events/rcs0-busy').write_text('config=0x0')
        (self.pmu / 'events/rcs0-busy.unit').write_text('ns')
        self.boot = self.mono = 10.
        self.count = 0
        self.fds = []
        self.stack = self.enterContext(ExitStack())
        self.stack.enter_context(patch.object(intel.time, 'monotonic', side_effect=lambda: self.mono))
        self.stack.enter_context(patch.object(intel.time, 'clock_gettime', side_effect=lambda _: self.boot))
        self.stack.enter_context(patch.object(intel.time, 'sleep', side_effect=self.sleep))
        self.stack.enter_context(patch.object(intel, '_open_event', side_effect=self.open_event))

    def sleep(self, seconds):
        self.mono += seconds
        self.boot += seconds

    def open_event(self, *args, **kwargs):
        fd = os.open('/dev/null', os.O_RDONLY)
        self.fds.append(fd)
        return fd

    def read(self, *args):
        self.count += 1
        return (10, 100, 100) if self.count == 1 else (30, 200, 200)

    def sample(self, read=None):
        with patch.object(intel, '_counter', side_effect=read or self.read):
            result = intel._sample_engines(self.pmu, 'i915', [])
        for fd in self.fds:
            with self.assertRaises(OSError):
                os.fstat(fd)
        return result

    def test_suspend_between_counter_reads_is_unknown(self):
        def suspend(seconds):
            self.sleep(seconds)
            self.boot += 60
        with patch.object(intel.time, 'sleep', side_effect=suspend):
            self.assertEqual(self.sample(), [{'name': 'rcs0', 'percent': None}])

    def test_stall_in_first_or_last_counter_read_is_unknown(self):
        for index in (1, 2):
            with self.subTest(index=index):
                self.count = 0
                self.fds.clear()
                def read(*args):
                    result = self.read(*args)
                    if self.count == index:
                        self.boot += 6
                        self.mono += 6
                    return result
                self.assertEqual(self.sample(read), [{'name': 'rcs0', 'percent': None}])

    def test_unavailable_boot_clock_is_unknown(self):
        with patch.object(intel.time, 'clock_gettime', side_effect=OSError('clock')):
            self.assertEqual(self.sample(), [{'name': 'rcs0', 'percent': None}])

    def test_pmu_replacement_during_sampling_is_unknown(self):
        def read(*args):
            result = self.read(*args)
            if self.count == 2:
                self.pmu.rename(self.root / 'retired')
                self.pmu.mkdir()
            return result
        self.assertEqual(self.sample(read), [{'name': 'rcs0', 'percent': None}])

    def test_same_pci_address_replaced_is_not_same_device(self):
        pci = self.root / '0000:00:02.0'
        pci.mkdir()
        (pci / 'vendor').write_text('0x8086')
        driver = self.root / 'i915'
        driver.mkdir()
        (pci / 'driver').symlink_to(driver)
        (pci / 'drm').mkdir()
        card = self.root / 'card0'
        card.mkdir()
        (card / 'device').symlink_to(pci)
        def replace(*args):
            pci.rename(self.root / 'old-pci')
            pci.mkdir()
            (pci / 'vendor').write_text('0x8086')
            (pci / 'driver').symlink_to(driver)
            return [{'name': 'rcs0', 'percent': 20.}]
        with patch.object(intel, '_sample_engines', side_effect=replace), patch.object(intel, '_abi_supported', return_value=True):
            self.assertEqual(intel.query_intel(self.root, 'card0', 'i915', pmu_root=self.root),
                             {'engines': [], 'vramUsedBytes': None, 'vramTotalBytes': None})

    def test_valid_counter_observation_preserves_value(self):
        self.assertEqual(self.sample(), [{'name': 'rcs0', 'percent': 20.}])
