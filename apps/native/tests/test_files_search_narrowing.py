"""File view narrowing: exact ordered results and bounded candidate work."""
import unittest
from unittest.mock import patch

from apps.native import files, files_tabs


def rows(n=5000):
    result = []
    for i in range(n):
        name = (f'Cafe\u0301_한글_scene_{i:04d}.blend' if i % 50 == 0
                else f'Straße_텍스처_{i:04d}.png' if i % 11 == 0
                else f'render_{i:04d}.exr')
        if i % 13 == 0:
            name = '.' + name
        result.append(dict(name=name, path='/work/' + name, kind='file', size=i % 20,
                           modifiedMs=i, hidden=name.startswith('.'),
                           previewKind='blend' if name.endswith('.blend') else 'image'))
    return result


def snapshot(items, **fields):
    return dict(path='/work', parent='/', rows=items, skipped=0, limited=False,
                nameOrdered=True, **fields)


QUERIES = ('c', 'ca', 'caf', 'café', 'café_한', 'café_한글',
           'café_한글_scene', 'café_한글_scene_005', 'café_한글_scene_0050')


class NarrowingTests(unittest.TestCase):
    def test_only_previous_matches_are_examined_during_typing(self):
        items = rows()
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(items), 'open')
        tab.category = '3d'
        with patch.object(files_tabs, 'filter_rows', wraps=files.filter_rows) as filtered:
            for query in QUERIES:
                tab.query = query
                self.assertEqual(tab.visible_rows('name'),
                                 files.filter_rows(items, query, False, category='3d'))
            counts = [len(call.args[0]) for call in filtered.call_args_list]
        self.assertEqual(counts[0], 5000)
        self.assertLessEqual(max(counts[1:]), 100)
        self.assertEqual(counts[1], 92)

    def test_unicode_backspace_sort_category_hidden_and_return_list_isolation(self):
        items = rows()
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(items), 'open')
        for order in ('name', 'size', 'modified'):
            for hidden in (False, True):
                for category in ('all', '3d', 'image', 'preview'):
                    tab.hidden, tab.category = hidden, category
                    for query in ('', 'c', 'ca', 'cafe', 'cafe\u0301', 'CAFÉ', 'café_한',
                                  'c', 'STRASSE', 'strass', 'straße', 'render', 'ren',
                                  'not present', ''):
                        tab.query = query
                        expected = files.filter_rows(items, query, hidden, order,
                                                     name_ordered=True, category=category)
                        actual = tab.visible_rows(order)
                        self.assertEqual(actual, expected, (order, hidden, category, query))
                        if query == 'CAFÉ':
                            actual.clear()
                            self.assertEqual(tab.visible_rows(order), expected)

    def test_refresh_replaces_approval_mapping_and_invalidates_changed_rows(self):
        items = rows()
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(items), 'open')
        tab.query = 'café'
        original = tab.visible_rows('name')
        self.assertTrue(original)
        replacement = rows(60)
        tab.commit(snapshot(replacement, identities={'new': (1, 2)}), 'refresh')
        self.assertEqual(tab.visible_rows('name'), files.filter_rows(replacement, 'café', False))
        self.assertNotEqual(tab.visible_rows('name'), original)
        tab.commit(snapshot(list(replacement), identities={'replacement': (3, 4)}), 'refresh')
        self.assertEqual(tab.snapshot['identities'], {'replacement': (3, 4)})
        self.assertEqual(tab.visible_rows('name'), files.filter_rows(replacement, 'café', False))


if __name__ == '__main__':
    unittest.main()
