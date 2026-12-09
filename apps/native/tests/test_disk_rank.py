import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from apps.native.disk_scan import scan


class DiskRankTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_independent_top_lists_and_remainders(self):
        dense = self.root / 'dense'
        dense.write_bytes(b'x' * 8192)
        sparse = self.root / 'sparse'
        with sparse.open('wb') as stream:
            stream.truncate(8 * 1024 * 1024)
        if dense.stat().st_blocks <= sparse.stat().st_blocks:
            self.skipTest('filesystem does not distinguish sparse allocation')
        with patch('apps.native.disk_scan.MAX_ROWS', 1):
            result = scan(self.root)
        self.assertEqual(result['children'][0]['name'], 'dense')
        self.assertEqual(result['files'][0]['name'], 'dense')
        self.assertEqual(result['logicalChildren'][0]['name'], 'sparse')
        self.assertEqual(result['logicalFiles'][0]['name'], 'sparse')
        self.assertEqual(result['logicalOther'], 8192)
        self.assertEqual(result['other'], sparse.stat().st_blocks * 512)

    def test_nested_logical_order_and_duplicate_counts(self):
        a = self.root / 'a'
        b = self.root / 'b'
        a.mkdir()
        b.mkdir()
        (a / 'small').write_bytes(b'x' * 100)
        (b / 'large').write_bytes(b'x' * 200)
        os.link(b / 'large', b / 'duplicate')
        result = scan(self.root)
        self.assertEqual(result['logical'], 300)
        self.assertEqual([r['name'] for r in result['logicalChildren']], ['b', 'a'])
        self.assertEqual([r['logical'] for r in result['logicalFiles']], [200, 100])
        self.assertEqual(result['logicalOther'], 0)

    def test_empty_cancel_and_partial_rankings(self):
        result = scan(self.root, lambda: True)
        self.assertFalse(result['complete'])
        self.assertEqual(result['reason'], 'cancelled')
        self.assertEqual(result['logicalChildren'], [])
        for i in range(4):
            (self.root / str(i)).write_bytes(b'x' * 100)
        with patch('apps.native.disk_scan.MAX_ENTRIES', 2):
            result = scan(self.root)
        self.assertFalse(result['complete'])
        self.assertEqual(result['reason'], 'entry-limit')
        self.assertEqual(sum(r['logical'] for r in result['logicalChildren']) + result['logicalOther'], result['logical'])
        self.assertEqual(len(result['logicalFiles']), 2)

    def test_category_aggregation_excludes_hardlink_duplicates(self):
        (self.root / 'material.EXR').write_bytes(b'a' * 120)
        (self.root / 'mesh.blend').write_bytes(b'b' * 240)
        (self.root / 'readme.txt').write_bytes(b'c' * 20)
        os.link(self.root / 'material.EXR', self.root / 'same.EXR')
        result = scan(self.root)
        categories = {r['name']: r for r in result['categories']}
        self.assertEqual(categories['images']['logical'], 120)
        self.assertEqual(categories['images']['count'], 1)
        self.assertEqual(categories['models']['logical'], 240)
        self.assertEqual(categories['documents']['logical'], 20)
        self.assertEqual(sum(r['logical'] for r in categories.values()), result['logical'])

    def test_flat_asset_scan_avoids_per_entry_path_objects(self):
        from apps.native import disk_scan
        for i in range(512):
            (self.root / f'asset-{i}.BLEND').write_bytes(b'x')
        with patch.object(disk_scan, 'Path', wraps=Path) as paths:
            got = scan(self.root)
        self.assertTrue(got['complete'])
        self.assertEqual(got['logical'], 512)
        self.assertEqual(got['categories'], [dict(name='models', allocated=got['allocated'],
                                                 logical=512, count=512)])
        self.assertLess(paths.call_count, 10)
        self.assertEqual(len(got['logicalFiles']), 100)

    def test_suffix_edge_cases_match_pathlib_and_double_slash_paths(self):
        from apps.native import disk_scan
        names = ['.PNG', '..PNG', '...PNG', '.hidden.PNG', '...', 'a.',
                 'a..png', '한글.BLEND', 'a.tar.gz', 'a.ＰＮＧ', 'a\udcff.png']
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(disk_scan.file_category(name),
                                 disk_scan.SUFFIX_TYPE.get(Path(name).suffix.lower(), 'other'))
                (self.root / name).write_bytes(b'x')
        result = scan('/' + str(self.root))
        self.assertTrue(result['complete'])
        self.assertEqual({r['path'] for r in result['files']},
                         {str(Path('/' + str(self.root)) / name) for name in names})
