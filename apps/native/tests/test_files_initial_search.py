"""Korean initial search and its interaction with the existing tab cache."""
import unittest
import unicodedata
from unittest.mock import patch

from apps.native import files, files_tabs


def row(name, size=1):
    return dict(name=name, path='/work/' + name, kind='file', size=size,
                modifiedMs=size, hidden=name.startswith('.'), previewKind='')


def snapshot(rows):
    return dict(path='/work', parent='/', rows=rows, skipped=0, limited=False,
                nameOrdered=True)


class InitialSearchTests(unittest.TestCase):
    def setUp(self):
        self.items = [row('가슴_scene.blend', 4), row('교실_scene.png', 2),
                      row('ㄱㅅ_scene.blend', 3), row('.가수_scene.blend', 9),
                      row('가-수.blend'), row('가A수.blend'), row('까치.blend'),
                      row(unicodedata.normalize('NFD', '고양이.blend'))]

    def test_initials_and_mixed_words_compose_with_filters(self):
        self.assertEqual(files.filter_rows(self.items, 'ㄱㅅ SCENE', False, category='3d'),
                         [self.items[0], self.items[2]])
        self.assertEqual(files.filter_rows(self.items, 'ᄀᄉ scene', True, 'size',
                                           category='3d', name_ordered=True),
                         [self.items[3], self.items[0], self.items[2]])
        self.assertEqual(files.filter_rows(self.items, 'ㄱㅇㅇ', False), self.items[7:])
        self.assertEqual(files.filter_rows(self.items, 'ㄲㅊ', False), self.items[6:7])

    def test_literals_and_boundaries(self):
        self.assertEqual(files.filter_rows(self.items, '"ㄱㅅ"', False), self.items[2:3])
        self.assertEqual(files.filter_rows(self.items, 'ㄱㅅ', False), self.items[:3])
        self.assertEqual(files.filter_rows(self.items, '가슴', False), self.items[:1])
        self.assertEqual(files.filter_rows(self.items, 'ㄱㅅ_scene', False), self.items[2:3])
        self.assertEqual(files.filter_rows(self.items, 'ㄳ', False), [])

    def test_every_modern_syllable_maps_to_its_initial(self):
        initials = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ'
        for i, initial in enumerate(initials):
            syllables = ''.join(chr(0xAC00 + i * 588 + j) for j in range(588))
            self.assertEqual(files.initial_key(syllables), initial * 588)

    def test_cached_query_matches_direct_search_when_mode_or_filters_change(self):
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(self.items), 'open')
        for order in ('name', 'size', 'name-desc'):
            for hidden in (False, True):
                for category in ('all', '3d', 'image'):
                    tab.hidden, tab.category = hidden, category
                    for query in ('', '"ㄱㅅ"', 'ㄱㅅ', 'ㄱ', 'ㄱㅅ', 'ㄱㅅ scene',
                                  'scene ㄱㅅ', 'scene', 'ᄀ', 'ᄀᄉ', '가', '가슴', ''):
                        tab.query = query
                        self.assertEqual(tab.visible_rows(order), files.filter_rows(
                            self.items, query, hidden, order, category=category,
                            name_ordered=True), (query, hidden, category, order))

    def test_empty_view_cache_survives_initial_search(self):
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(self.items), 'open')
        expected = files.filter_rows(self.items, '', False)
        with patch.object(files_tabs, 'filter_rows', wraps=files.filter_rows) as filtered:
            self.assertEqual(tab.visible_rows('name'), expected)
            self.assertEqual(tab.visible_rows('name'), expected)
            self.assertEqual(filtered.call_count, 1)
            tab.query = 'ㄱㅅ'
            self.assertEqual(tab.visible_rows('name'), self.items[:3])
            tab.query = ''
            self.assertEqual(tab.visible_rows('name'), expected)
            self.assertEqual(tab.visible_rows('name'), expected)
            self.assertEqual(filtered.call_count, 3)

    def test_initial_index_is_lazy_reused_and_invalidated(self):
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(self.items), 'open')
        with patch.object(files, 'index_initials', wraps=files.index_initials) as index:
            tab.visible_rows('name')
            tab.query = 'scene'
            tab.visible_rows('name')
            self.assertEqual(index.call_count, 0)
            tab.query = 'ㄱ'
            tab.visible_rows('name')
            with patch.object(files_tabs, 'filter_rows', wraps=files.filter_rows) as filtered:
                tab.query = 'ㄱㅅ'
                self.assertEqual(tab.visible_rows('name'), self.items[:3])
                self.assertLess(len(filtered.call_args.args[0]), len(self.items))
            self.assertEqual(index.call_count, 1)
            tab.commit(snapshot([row('기술.blend')]), 'refresh')
            self.assertEqual(tab.visible_rows('name')[0]['name'], '기술.blend')
            self.assertEqual(index.call_count, 2)


if __name__ == '__main__':
    unittest.main()
