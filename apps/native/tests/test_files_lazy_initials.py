"""Lazy mixed Korean file-name search and exact snapshot lifetime."""
import unittest
from unittest.mock import patch

from apps.native import files, files_tabs


def row(name, size=1):
    return dict(name=name, path='/work/' + name, kind='file', size=size,
                modifiedMs=size, hidden=name.startswith('.'), previewKind='')


def snapshot(rows, **fields):
    return dict(path='/work', parent='/', rows=rows, skipped=0, limited=False,
                nameOrdered=True, **fields)


class LazyInitialTests(unittest.TestCase):
    def test_selective_mixed_query_projects_only_needed_names(self):
        rows = [row(f'고양이_{i}.png') for i in range(500)]
        rows.extend([row('가슴_rare.blend'), row('ㄱㅅ_rare.blend'), row('가-수_rare.blend')])
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(rows), 'open')
        with patch.object(files, 'initial_key', wraps=files.initial_key) as project:
            tab.query = 'ㄱㅅ rare'
            self.assertEqual(tab.visible_rows('name'), rows[-3:-1])
            self.assertEqual(project.call_count, 2)
            tab.query = 'ㄱㅅ rare blend'
            self.assertEqual(tab.visible_rows('name'), rows[-3:-1])
            self.assertEqual(project.call_count, 2)
            tab.query = 'ㄱㅅ missing'
            self.assertEqual(tab.visible_rows('name'), [])
            self.assertEqual(project.call_count, 2)

    def test_widening_completes_index_and_refresh_discards_old_keys(self):
        rows = [row('가슴_rare.blend'), row('ㄱㅅ_literal.blend'), row('교실.png')]
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(rows), 'open')
        with patch.object(files, 'initial_key', wraps=files.initial_key) as project:
            tab.query = 'ㄱㅅ rare'
            self.assertEqual(tab.visible_rows('name'), rows[:1])
            self.assertEqual(project.call_count, 1)
            tab.query = 'ㄱㅅ'
            self.assertEqual(tab.visible_rows('name'), rows)
            self.assertEqual(project.call_count, len(rows))
            index = tab._initial_keys
            tab.commit(snapshot(list(rows), identities={'new': (1, 2)}), 'refresh')
            self.assertIs(tab._initial_keys, index)
            self.assertEqual(tab.snapshot['identities'], {'new': (1, 2)})
            self.assertEqual(tab.visible_rows('name'), rows)
            self.assertEqual(project.call_count, len(rows))
            replacement = [row('기술_rare.blend')]
            tab.commit(snapshot(replacement), 'refresh')
            self.assertIsNone(tab._initial_keys)
            self.assertEqual(tab.visible_rows('name'), replacement)
            self.assertEqual(project.call_count, len(rows) + 1)

    def test_mixed_and_pure_modes_match_direct_filter(self):
        rows = [row(name, i) for i, name in enumerate([
            '가슴_scene.blend', 'ᄀᄉ_scene.png', 'ㄱㅅ_scene.blend', '.가수_scene.blend',
            '가-수.blend', '가A수.blend', '까치.blend', '고양이.blend', 'ㄱᄉ_rare.blend'])]
        rows.sort(key=lambda row: files._name_key(row['name']))
        for order in files.SORT_ORDERS:
            for hidden in (False, True):
                for category in ('all', '3d', 'image'):
                    tab = files_tabs.BrowserTab()
                    tab.commit(snapshot(rows), 'open')
                    tab.hidden, tab.category = hidden, category
                    for query in ('ㄱㅅ scene', 'ㄱㅅ scene blend', 'ᄀᄉ scene', 'ㄱㅅ', 'ㄱ',
                                  '"ㄱㅅ"', 'ㄱㅅ_scene', 'scene', 'ㄱㅅ rare', 'ㄱㅅ', 'ㄱㅇㅇ', ''):
                        tab.query = query
                        self.assertEqual(tab.visible_rows(order), files.filter_rows(
                            rows, query, hidden, order, category=category, name_ordered=True))


if __name__ == '__main__':
    unittest.main()
