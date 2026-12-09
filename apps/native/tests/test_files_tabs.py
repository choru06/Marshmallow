import unittest
from unittest.mock import patch

from apps.native.files import filter_rows

from apps.native.files_tabs import BrowserTabs, MAX_HISTORY, MAX_TABS


def snapshot(path):
    return {'path': path, 'parent': '/', 'rows': [], 'skipped': 0, 'limited': False}


class BrowserTabsTests(unittest.TestCase):
    def setUp(self):
        self.tabs = BrowserTabs()
        self.tabs.active.commit(snapshot('/home'), 'open')

    def test_new_tab_shares_snapshot_not_mutable_state(self):
        first = self.tabs.active
        first.commit(snapshot('/작업'), 'open')
        first.query, first.hidden, first.grid, first.error = '텍스처', True, True, 'error'
        self.assertTrue(self.tabs.new())
        second = self.tabs.active
        self.assertIs(second.snapshot, first.snapshot)
        self.assertEqual((second.query, second.hidden, second.grid, second.error), ('', False, False, ''))
        self.assertEqual(second.back, [])
        second.commit(snapshot('/render'), 'open')
        self.assertEqual(first.path, '/작업')
        self.assertEqual(first.back, ['/home'])
        self.assertTrue(self.tabs.select(0))
        self.assertEqual((self.tabs.active.query, self.tabs.active.hidden, self.tabs.active.grid), ('텍스처', True, True))

    def test_independent_back_forward_and_refresh(self):
        first = self.tabs.active
        first.commit(snapshot('/a'), 'open')
        first.commit(snapshot('/b'), 'open')
        first.commit(snapshot('/a'), 'back')
        self.tabs.new()
        second = self.tabs.active
        second.commit(snapshot('/c'), 'open')
        second.commit(snapshot('/a'), 'back')
        second.commit(snapshot('/c'), 'forward')
        self.assertEqual((first.back, first.forward), (['/home'], ['/b']))
        first.commit(snapshot('/a'), 'refresh')
        self.assertEqual(first.forward, ['/b'])
        first.commit(snapshot('/d'), 'open')
        self.assertEqual(first.forward, [])
        self.assertEqual(second.path, '/c')

    def test_close_and_limits(self):
        self.assertFalse(self.tabs.close_current())
        for _ in range(MAX_TABS - 1):
            self.assertTrue(self.tabs.new())
        self.assertFalse(self.tabs.new())
        self.assertTrue(self.tabs.select(2))
        next_tab = self.tabs.tabs[3]
        self.assertTrue(self.tabs.close_current())
        self.assertIs(self.tabs.active, next_tab)
        self.tabs.select(len(self.tabs.tabs) - 1)
        self.assertTrue(self.tabs.close_current())
        self.assertEqual(self.tabs.index, len(self.tabs.tabs) - 1)
        self.assertFalse(self.tabs.select(-1))
        self.assertFalse(self.tabs.select(99))
        self.assertFalse(self.tabs.select(True))

    def test_history_is_bounded_and_labels_are_exact(self):
        tab = self.tabs.active
        for i in range(MAX_HISTORY + 10):
            tab.commit(snapshot('/' + str(i)), 'open')
        self.assertEqual(len(tab.back), MAX_HISTORY)
        self.assertEqual(tab.back[0], '/9')
        tab.commit(snapshot('/작업/ a '), 'open')
        self.assertEqual(self.tabs.labels(), [{'path': '/작업/ a ', 'name': ' a '}])

    def test_no_tab_from_unloaded_folder(self):
        tabs = BrowserTabs()
        self.assertFalse(tabs.new())
        self.assertEqual(len(tabs.tabs), 1)

    def test_reopen_restores_navigation_with_fresh_snapshot(self):
        self.tabs.new()
        tab = self.tabs.active
        tab.commit(snapshot('/work'), 'open')
        tab.commit(snapshot('/render'), 'open')
        tab.commit(snapshot('/work'), 'back')
        tab.query, tab.hidden, tab.grid, tab.error = 'scene', True, True, 'stale'
        tab.category = 'image'
        self.assertTrue(self.tabs.close_current())
        self.assertEqual(self.tabs.reopen_path, '/work')
        fresh = snapshot('/work')
        self.assertTrue(self.tabs.reopen(fresh))
        restored = self.tabs.active
        self.assertIs(restored.snapshot, fresh)
        self.assertEqual(restored.category, 'image')
        self.assertEqual((restored.back, restored.forward), (['/home'], ['/render']))
        self.assertEqual((restored.query, restored.hidden, restored.grid, restored.error), ('scene', True, True, ''))
        self.assertEqual(self.tabs.reopen_path, '')

    def test_lifo_position_and_mismatched_scan(self):
        self.tabs.new()
        self.tabs.active.commit(snapshot('/a'), 'open')
        self.tabs.new()
        self.tabs.active.commit(snapshot('/b'), 'open')
        self.tabs.select(1)
        self.tabs.close_current()
        self.tabs.close_current()
        self.assertEqual(self.tabs.reopen_path, '/b')
        self.assertFalse(self.tabs.reopen(snapshot('/different')))
        self.assertEqual(self.tabs.active.path, '/home')
        self.assertEqual(self.tabs.reopen_path, '/b')
        self.assertTrue(self.tabs.reopen(snapshot('/b')))
        self.assertTrue(self.tabs.reopen(snapshot('/a')))
        self.assertEqual([tab.path for tab in self.tabs.tabs], ['/home', '/a', '/b'])

    def test_bounded_closed_history_and_tab_limit(self):
        for i in range(MAX_TABS + 2):
            self.tabs.new()
            self.tabs.active.commit(snapshot('/' + str(i)), 'open')
            self.tabs.close_current()
        for i in reversed(range(2, MAX_TABS + 2)):
            if len(self.tabs.tabs) == MAX_TABS:
                self.assertEqual(self.tabs.reopen_path, '')
                self.assertFalse(self.tabs.reopen(snapshot('/' + str(i))))
                break
            self.assertEqual(self.tabs.reopen_path, '/' + str(i))
            self.assertTrue(self.tabs.reopen(snapshot('/' + str(i))))
        self.assertEqual(len(self.tabs._closed_tabs), 1)

    def test_discard_unavailable_tab_keeps_older_history(self):
        self.tabs.new()
        self.tabs.active.commit(snapshot('/older'), 'open')
        self.tabs.close_current()
        self.tabs.new()
        self.tabs.active.commit(snapshot('/missing'), 'open')
        self.tabs.close_current()
        current = self.tabs.active
        self.assertTrue(self.tabs.discard_closed())
        self.assertIs(self.tabs.active, current)
        self.assertEqual(self.tabs.reopen_path, '/older')
        self.assertTrue(self.tabs.reopen(snapshot('/older')))
        self.assertFalse(self.tabs.discard_closed())

def make_snapshot(path, rows):
    return {'path': path, 'parent': '/', 'rows': rows, 'skipped': 0, 'limited': False}


def row(name, kind='file', size=0, modified=None):
    return {'name': name, 'kind': kind, 'size': size, 'modifiedMs': modified,
            'hidden': name.startswith('.')}


class ViewCacheTests(unittest.TestCase):
    def test_reverse_order_cache_keeps_search_and_refresh_independent(self):
        from apps.native.files import _name_key
        rows = [row('folder2','directory'), row('folder10','directory'),
                row('frame2.blend',size=9,modified=1), row('frame10.blend',size=1,modified=9),
                row('frame3.blend',size=3,modified=3), row('.frame4.blend',size=2,modified=2)]
        rows.sort(key=lambda r: (r['kind'] != 'directory', _name_key(r['name'])))
        tab = BrowserTabs().active
        tab.commit(dict(make_snapshot('/work',rows),nameOrdered=True),'open')
        with patch('apps.native.files_tabs.filter_rows', wraps=filter_rows) as filtered:
            for _ in range(2):
                for order in ('name-desc','size-asc','modified-asc'):
                    for query, hidden in (('',False),('frame',True),('frame blend',True),('',True)):
                        tab.query, tab.hidden = query, hidden
                        self.assertEqual(tab.visible_rows(order),
                            filter_rows(rows,query,hidden,order,name_ordered=True))
            self.assertEqual([c.args[3] for c in filtered.call_args_list if c.args[3] != 'name'],
                             ['name-desc','size-asc','modified-asc'])
        replacement = [row('new.blend',size=1,modified=1)]
        tab.commit(dict(make_snapshot('/work',replacement),nameOrdered=True),'refresh')
        self.assertEqual(tab.visible_rows('modified-asc'),replacement)

    def test_sorted_view_reuses_order_until_snapshot_replaced(self):
        rows = [row('폴더', 'directory'), row('.hidden.txt', size=99, modified=400),
                row('a.txt', size=1, modified=100), row('b.txt', size=8, modified=200),
                row('Cafe\u0301.txt', size=8, modified=300), row('link', 'link')]
        tabs = BrowserTabs()
        tab = tabs.active
        tab.commit(make_snapshot('/work', rows), 'open')
        with patch('apps.native.files_tabs.filter_rows', wraps=filter_rows) as filtered:
            for order in ('size', 'modified', 'name', 'size', 'modified'):
                for query, hidden in (('', False), ('txt', True), ('CAFÉ', False), ('', True)):
                    tab.query, tab.hidden = query, hidden
                    self.assertEqual(tab.visible_rows(order), filter_rows(rows, query, hidden, order))
            expensive = [call for call in filtered.call_args_list if call.args[3] != 'name']
            self.assertEqual([call.args[3] for call in expensive], ['size', 'modified'])
            replacement = [row('new.txt', size=100, modified=500)]
            tab.commit(make_snapshot('/work', replacement), 'refresh')
            self.assertEqual(tab.visible_rows('size'), replacement)
            self.assertEqual(tab.visible_rows('modified'), replacement)
        self.assertEqual(len(rows), 6)

    def test_scan_order_reused_for_size_and_modified_ties(self):
        import os
        import tempfile
        from pathlib import Path
        from apps.native.files import _name_key, scan_directory

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('frame10', 'frame2', 'frame02', 'Cafe\u0301', 'CAFÉ', '.hidden'):
                for suffix in ('.blend', '.png'):
                    file = root / (name + suffix)
                    file.write_bytes(b'x' * (1 if suffix == '.blend' else 2))
                    os.utime(file, (100, 100))
            for name in ('folder10', 'folder2'):
                (root / name).mkdir()
            (root / 'link2').symlink_to(root / 'frame2.blend')
            os.mkfifo(root / 'pipe10')
            snapshot = scan_directory(tmp)
            rows = snapshot['rows']
            original = list(rows)
            tab = BrowserTabs().active
            tab.commit(snapshot, 'open')
            expected = {(order, query, hidden): filter_rows(rows, query, hidden, order)
                        for order in ('size', 'modified')
                        for query in ('', 'CAFÉ', 'frame')
                        for hidden in (False, True)}
            with patch('apps.native.files._name_key', wraps=_name_key) as keys:
                for (order, query, hidden), wanted in expected.items():
                    tab.query, tab.hidden = query, hidden
                    actual = tab.visible_rows(order)
                    self.assertEqual(actual, wanted)
                    for result, source in zip(actual, wanted):
                        self.assertIs(result, source)
                self.assertEqual(keys.call_count, 0)
            self.assertEqual(rows, original)

            # An unmarked snapshot has no guaranteed name order.
            tab.commit(make_snapshot(tmp, list(reversed(rows))), 'open')
            tab.query, tab.hidden = '', True
            self.assertEqual(tab.visible_rows('size'), filter_rows(rows, '', True, 'size'))

    def test_new_tab_filters_independently_and_refresh_does_not_leak(self):
        rows = [row('a.txt', size=1, modified=100), row('b.txt', size=8, modified=200)]
        tabs = BrowserTabs()
        first = tabs.active
        first.commit(make_snapshot('/work', rows), 'open')
        first.query = 'a'
        self.assertEqual(first.visible_rows('size'), rows[:1])
        self.assertTrue(tabs.new())
        second = tabs.active
        self.assertEqual(second.visible_rows('size'), rows[::-1])
        second.commit(make_snapshot('/work', [row('c.txt', size=99, modified=300)]), 'refresh')
        self.assertEqual([r['name'] for r in second.visible_rows('size')], ['c.txt'])
        self.assertEqual(first.visible_rows('size'), rows[:1])
        with self.assertRaises(ValueError):
            first.visible_rows('invalid')


class SearchIndexTests(unittest.TestCase):
    def test_search_reuses_normalized_names_across_queries(self):
        from apps.native.files import _key
        rows = [row(f'Cafe\u0301_한글_{i:04d}.blend') for i in range(200)]
        tab = BrowserTabs().active
        tab.commit(make_snapshot('/work', rows), 'open')
        queries = ('c', 'ca', 'CAFÉ', '한글', '0001', '', 'blend')
        expected = [filter_rows(rows, query, False) for query in queries]
        with patch('apps.native.files._key', wraps=_key) as normalize:
            for query, wanted in zip(queries, expected):
                tab.query = query
                self.assertEqual(tab.visible_rows('name'), wanted)
            self.assertEqual(normalize.call_count, len(rows) + len(queries))

    def test_search_index_refresh_and_tab_isolation(self):
        rows = [row('Cafe\u0301.txt', size=1, modified=10),
                row('.CAFÉ.txt', size=2, modified=20),
                row('Straße.txt', size=3, modified=30)]
        tabs = BrowserTabs()
        first = tabs.active
        first.commit(make_snapshot('/work', rows), 'open')
        first.query = 'CAFÉ'
        self.assertEqual(first.visible_rows('name'), rows[:1])
        self.assertTrue(tabs.new())
        second = tabs.active
        second.query = 'STRASSE'
        self.assertEqual(second.visible_rows('modified'), rows[2:])
        first.hidden = True
        self.assertEqual(first.visible_rows('size'), [rows[1], rows[0]])
        updated = [row('CAFÉ-new.txt', size=3, modified=30)]
        first.commit(make_snapshot('/work', updated), 'refresh')
        self.assertEqual(first.visible_rows('name'), updated)
        self.assertEqual(second.visible_rows('modified'), rows[2:])


class AssetFilterTests(unittest.TestCase):
    def test_category_is_tab_local_and_composes_with_sorted_cache(self):
        rows = [row('a.png', size=2, modified=1), row('b.EXR', size=8, modified=2),
                row('c.blend', size=10, modified=3), row('folder', 'directory')]
        tabs = BrowserTabs()
        first = tabs.active
        first.commit(make_snapshot('/work', rows), 'open')
        first.category = 'image'
        with patch('apps.native.files_tabs.filter_rows', wraps=filter_rows) as filtered:
            self.assertEqual(first.visible_rows('size'), [rows[1], rows[0]])
            first.query = 'a'
            self.assertEqual(first.visible_rows('size'), rows[:1])
            first.query, first.category = '', '3d'
            self.assertEqual(first.visible_rows('size'), rows[2:3])
            self.assertEqual(len([call for call in filtered.call_args_list
                                  if call.args[3] == 'size']), 1)
        self.assertTrue(tabs.new())
        second = tabs.active
        self.assertEqual(second.category, 'all')
        self.assertEqual(second.visible_rows('name'), rows)
        self.assertTrue(tabs.select(0))
        self.assertEqual(first.category, '3d')
        replacement = [row('new.obj', size=20, modified=4), row('new.png', size=4, modified=5)]
        first.commit(make_snapshot('/work', replacement), 'refresh')
        self.assertEqual(first.visible_rows('size'), replacement[:1])
        self.assertEqual(second.visible_rows('name'), rows)
