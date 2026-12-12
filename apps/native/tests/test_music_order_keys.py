"""Exact order, normalization work and snapshot lifetime of music list sorting."""
import importlib.util
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(importlib.util.find_spec('mutagen') and importlib.util.find_spec('PIL'),
                     'optional music runtime required')
class MusicOrderTests(unittest.TestCase):
    def setUp(self):
        from apps.native import music_core
        self.core = music_core
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = music_core.MusicLibrary(Path(tmp.name) / 'private' / 'music.db')
        self.addCleanup(self.store.close)

    def populate(self, rows):
        with self.store.transaction():
            self.store.db.execute('DELETE FROM tracks')
            self.store.db.executemany('INSERT INTO tracks VALUES (?,?,?,?,?,?,?,?)', rows)

    def reference(self):
        rows = [dict(row) for row in self.store.db.execute(
            'SELECT id,path,title,artist,album,duration,length(art)>0 AS hasArt FROM tracks')]
        return sorted(rows, key=lambda row: tuple(self.core.search_key(row[k])
                      for k in ('artist','album','title','path')))

    def test_long_paths_only_normalized_for_ties_and_new_observation_is_current(self):
        prefix = '/음악/프로젝트/앨범/아티스트/작업/' * 12
        rows = [(f'{i:032x}',prefix+f'{i}.mp3','stamp',f'노래 {i}','가수','앨범',i,b'')
                for i in range(500)]
        self.populate(rows)
        expected = self.reference()
        with patch.object(self.core,'search_key',wraps=self.core.search_key) as key:
            self.assertEqual(self.store.rows(),expected)
            self.assertEqual(sum(call.args[0].startswith(prefix) for call in key.call_args_list),0)
            self.assertEqual(key.call_count,502)
        self.store.db.execute("UPDATE tracks SET title='AAAA' WHERE id=?",('0'*32,))
        self.assertEqual(self.store.rows(),self.reference())
        self.assertNotEqual(self.store.rows(),expected)
        # Equal normalized metadata and canonically equivalent paths retain stable input order.
        rows[0] = ('0'*32,prefix+'Café.mp3','stamp','Title','Artist','Album',0,b'')
        rows[1] = ('0'*31+'1',prefix+'Cafe\u0301.mp3','stamp','title','artist','album',1,b'')
        self.populate(rows)
        expected = self.reference()
        with patch.object(self.core,'search_key',wraps=self.core.search_key) as key:
            self.assertEqual(self.store.rows(),expected)
            self.assertEqual(sum(call.args[0].startswith(prefix) for call in key.call_args_list),2)

    def test_random_metadata_order_all_sizes_and_paths(self):
        rng = random.Random(818)
        pool = ['Café','Cafe\u0301','CAFÉ','한글','한글','Straße','STRASSE','İ','Σ','ς','','abc']
        for size in (0,1,31,32,127,128,129,500,1000):
            for prefix in ('/music/','/음악/작업/프로젝트/앨범/파일/'*12):
                with self.subTest(size=size,prefix=prefix[:12]):
                    rows = [(f'{i:032x}',prefix+rng.choice(pool)+f'{i:04d}.mp3','stamp',
                             rng.choice(pool),rng.choice(pool),rng.choice(pool),i,b'')
                            for i in range(size)]
                    rng.shuffle(rows)
                    self.populate(rows)
                    self.assertEqual(self.store.rows(),self.reference())

    def test_corrupt_metadata_still_rejected(self):
        self.populate([('0'*32,'/music/test.mp3','stamp','title','x'*1025,'album',0,b'')])
        with self.assertRaisesRegex(ValueError,'invalid-track'):
            self.store.rows()


if __name__ == '__main__':
    unittest.main()
