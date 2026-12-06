import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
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
