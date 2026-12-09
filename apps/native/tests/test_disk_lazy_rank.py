"""Disk rankings: real stat data, tie ordering and lazy row creation."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from apps.native import disk_scan as m


class RankTests(unittest.TestCase):
    def test_rank_matches_full_sort_with_ties_and_sparse_files(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for i in range(90):
                p = root / f'{i:03}.blend'
                if i % 3 == 0:
                    with p.open('wb') as f: f.truncate(100000+(i%7)*4096)
                else:
                    p.write_bytes(b'x' * (4096*(1+i%8)))
            with os.scandir(root) as entries:
                expected = [(e.name,e.stat().st_blocks*512,e.stat().st_size) for e in entries]
            with patch.object(m,'MAX_ROWS',7):
                result = m.scan(root)
            for field,metric in [('files',1),('children',1),('logicalFiles',2),('logicalChildren',2)]:
                ordered = sorted(enumerate(expected),key=lambda p:(p[1][metric],p[0]),reverse=True)[:7]
                self.assertEqual([r['name'] for r in result[field]], [v[0] for _,v in ordered])
            self.assertEqual(result['logical'],sum(v[2] for v in expected))
            self.assertTrue(result['complete'])

    def test_small_rows_not_materialized_after_large_rows(self):
        # Deterministic scan order without assuming filesystem readdir order.
        # Real DirEntry objects and stat, just reorder the iteration.
        class OrderedScan:
            def __init__(self,entries): self.entries=entries
            def __enter__(self): return iter(sorted(self.entries,key=lambda e:e.name))
            def __exit__(self,*args): self.entries.close()
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for i in range(3): (root/f'a{i}').write_bytes(b'x'*65536)
            for i in range(200): (root/f'z{i:03}').touch()
            original=os.scandir
            allocations=[]
            def counted_dict(*args,**kwargs):
                if 'directory' in kwargs: allocations.append(kwargs['path'])
                return dict(*args,**kwargs)
            with patch.object(m,'MAX_ROWS',3), patch.object(m,'dict',side_effect=counted_dict,create=True), \
                 patch.object(m.os,'scandir',side_effect=lambda fd:OrderedScan(original(fd))):
                result=m.scan(root)
            self.assertEqual(result['counters']['entries'],203)
            self.assertEqual(len(allocations),6) # three files + three immediate-child rows
            self.assertEqual(len(result['files']),3)


if __name__ == '__main__':
    unittest.main()
