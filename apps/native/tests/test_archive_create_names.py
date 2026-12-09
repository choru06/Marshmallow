"""ZIP creation's portable-path preflight shares validated components."""
import random
import unicodedata
import unittest
from unittest.mock import patch

from apps.native import archive_zip as m


def plan(paths):
    return tuple((p, d, None) for p, d in paths)


def baseline(root_name, plan):
    names = set()
    for relative, is_dir, _ in plan:
        parts = m._parts(root_name + ('/' + relative if relative else ''), is_dir)
        key = tuple(unicodedata.normalize('NFC', x).casefold() for x in parts)
        if key in names:
            raise ValueError('conflicting ZIP paths')
        names.add(key)


class CreateNamesTests(unittest.TestCase):
    def test_differential(self):
        rng = random.Random(313)
        alphabet = ['a','B','한글','Cafe\u0301','Café','ß','SS','x y','a.b','.hidden',
                    '..','x\u202e','x:y','a'*256,' x','']
        for _ in range(500):
            paths = [('',True)] + [
                ('/'.join(rng.choice(alphabet) for j in range(rng.randrange(1,5))),
                 rng.choice([True,False])) for i in range(rng.randrange(1,30))]
            def result(fn):
                try:
                    fn('root', plan(paths))
                    return 'ok'
                except ValueError as error:
                    return str(error)
            self.assertEqual(result(baseline), result(m._check_create_names))

    def test_each_component_once(self):
        rows = plan([('',True),('텍스처',True),('텍스처/Cafe\u0301',True)] +
                    [(f'텍스처/Cafe\u0301/{i}.png',False) for i in range(100)])
        for fn, count in ((baseline,406),(m._check_create_names,103)):
            with patch.object(m,'_component',wraps=m._component) as component, \
                 patch.object(unicodedata,'normalize',wraps=unicodedata.normalize) as normalize:
                fn('프로젝트', rows)
            self.assertEqual((component.call_count,normalize.call_count),(count,count))

    def test_collisions_and_path_limits(self):
        for paths in ([('A',True),('a',True)], [('Café',True),('Cafe\u0301',True)],
                      [('a/../bad',False)], [('x/'*34+'a',False)],
                      [('/'.join(['a'*250]*17),False)]):
            for fn in (baseline,m._check_create_names):
                with self.subTest(paths=paths), self.assertRaises(ValueError):
                    fn('root', plan(paths))

    def test_regular_root(self):
        for fn in (baseline,m._check_create_names):
            fn('scene.blend', plan([('',False)]))
