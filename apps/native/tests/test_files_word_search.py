import unittest
from unittest.mock import patch

from apps.native import files, files_tabs


def row(name, size=1):
    return dict(name=name, path='/work/' + name, kind='file', size=size,
                modifiedMs=size, hidden=name.startswith('.'), previewKind='')


def snapshot(rows):
    return dict(path='/work', parent='/', rows=rows, skipped=0, limited=False,
                nameOrdered=True)


class WordSearchTests(unittest.TestCase):
    def setUp(self):
        self.items = [row('Cafe\u0301_한글_scene.blend', 4), row('scene Café 한글.fbx', 2),
                      row('scene_한글.png', 8), row('.CAFÉ_scene.blend', 10),
                      row('Straße_albedo.png', 1), row('scene CAFÉ.blend', 3)]

    def test_multiple_words_match_in_any_order_and_compose_with_filters(self):
        self.assertEqual(files.filter_rows(self.items, '한글 CAFÉ', False, category='3d'),
                         self.items[:2])
        self.assertEqual(files.filter_rows(self.items, 'ALBEDO STRASSE', False), self.items[4:5])
        self.assertEqual(files.filter_rows(self.items, 'scene café scene', True, 'size', category='3d',
                                           name_ordered=True),
                         [self.items[3], self.items[0], self.items[5], self.items[1]])

    def test_quoted_phrase_and_whitespace(self):
        self.assertEqual(files.filter_rows(self.items, '"scene café"', False),
                         [self.items[1], self.items[5]])
        self.assertEqual(files.filter_rows(self.items, '"scene FBX"', False), [])
        self.assertEqual(files.filter_rows(self.items, '  \t  ', False),
                         [r for r in self.items if not r['hidden']])

    def test_cache_widens_on_token_removal_or_phrase_to_words(self):
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(self.items), 'open')
        for query, expected in [('"scene café"', [1, 5]), ('scene café', [0, 1, 5]),
                                ('café scene 한글', [0, 1]), ('scene 한글', [0, 1, 2]),
                                ('한글', [0, 1, 2]), ('STRASSE albedo', [4]), ('', [0, 1, 2, 4, 5])]:
            tab.query = query
            self.assertEqual(tab.visible_rows('name'), [self.items[i] for i in expected], query)

    def test_refinement_reuses_candidates_and_reordering_reuses_result(self):
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(self.items), 'open')
        with patch.object(files_tabs, 'filter_rows', wraps=files.filter_rows) as filtered:
            tab.query = 'scene'
            self.assertEqual(tab.visible_rows('name'), [self.items[i] for i in (0, 1, 2, 5)])
            tab.query = 'scene café'
            self.assertEqual(tab.visible_rows('name'), [self.items[i] for i in (0, 1, 5)])
            tab.query = 'CAFÉ scene'
            result = tab.visible_rows('name')
            self.assertEqual(result, [self.items[i] for i in (0, 1, 5)])
            result.clear()
            self.assertEqual(tab.visible_rows('name'), [self.items[i] for i in (0, 1, 5)])
            self.assertEqual([len(c.args[0]) for c in filtered.call_args_list], [6, 4])

    def test_refresh_and_view_changes_do_not_reuse_stale_candidates(self):
        tab = files_tabs.BrowserTab(query='scene café', category='3d')
        tab.commit(snapshot(self.items), 'open')
        self.assertEqual(tab.visible_rows('size'), [self.items[i] for i in (0, 5, 1)])
        tab.hidden = True
        self.assertEqual(tab.visible_rows('size'), [self.items[i] for i in (3, 0, 5, 1)])
        tab.category = 'image'
        self.assertEqual(tab.visible_rows('size'), [])
        replacement = row('scene_café.png')
        tab.commit(snapshot([replacement]), 'refresh')
        self.assertEqual(tab.visible_rows('size'), [replacement])


if __name__ == '__main__':
    unittest.main()
