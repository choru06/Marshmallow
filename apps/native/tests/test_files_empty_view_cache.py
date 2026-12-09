"""The unsearched directory view is also a bounded, reusable observation."""
import unittest
from unittest.mock import patch
from apps.native import files, files_tabs


def fixture(count=5000):
    rows = []
    for i in range(count):
        name = (f'asset_{i:04d}.blend' if i % 10 == 0 else f'render_{i:04d}.png')
        if i % 13 == 0:
            name = '.' + name
        rows.append(dict(name=name, kind='file', path='/work/' + name, hidden=name.startswith('.'),
                         size=i % 7, modifiedMs=i))
    rows.sort(key=lambda row: files._name_key(row['name']))
    return rows


def snapshot(rows, **extra):
    return dict(path='/work', parent='/', rows=rows, skipped=0, limited=False,
                nameOrdered=True, **extra)


class EmptyViewTests(unittest.TestCase):
    def test_repeated_browse_and_metadata_refresh_do_not_refilter(self):
        rows = fixture()
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(rows, identities={'old': 1}), 'open')
        tab.category = '3d'
        expected = files.filter_rows(rows, '', False, category='3d')
        with patch.object(files_tabs, 'filter_rows', wraps=files.filter_rows) as filtered:
            first = tab.visible_rows('name')
            self.assertEqual(first, expected)
            first.clear()
            self.assertEqual(tab.visible_rows('name'), expected)
            tab.commit(snapshot(list(rows), identities={'fresh': 2}), 'refresh')
            self.assertEqual(tab.visible_rows('name'), expected)
            self.assertEqual(filtered.call_count, 1)
        self.assertEqual(tab.snapshot['identities'], {'fresh': 2})
        self.assertIs(tab.snapshot['rows'], rows)

    def test_first_term_only_examines_eligible_empty_view(self):
        rows = fixture()
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(rows), 'open')
        tab.category = '3d'
        eligible = tab.visible_rows('name')
        tab.query = 'asset_001'
        with patch.object(files_tabs, 'filter_rows', wraps=files.filter_rows) as filtered:
            self.assertEqual(tab.visible_rows('name'), files.filter_rows(rows, tab.query, False, category='3d'))
            self.assertEqual(len(filtered.call_args.args[0]), len(eligible))
        self.assertLess(len(eligible), len(rows) // 5)

    def test_exact_results_all_filters_and_invalidation(self):
        rows = fixture(300)
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot(rows), 'open')
        for order in files.SORT_ORDERS:
            for hidden in (False, True):
                for category in files.FILTER_CATEGORIES:
                    tab.hidden, tab.category = hidden, category
                    for query in ('', ' ', 'asset', 'asset 00', '', 'render', 'not found', ''):
                        tab.query = query
                        expected = files.filter_rows(rows, query, hidden, order,
                                                     name_ordered=True, category=category)
                        actual = tab.visible_rows(order)
                        self.assertEqual(actual, expected)
                        for a, b in zip(actual, expected):
                            self.assertIs(a, b)
        tab.query, tab.category, tab.hidden = '', 'all', False
        tab.visible_rows('name')
        fresh = fixture(31)
        tab.commit(snapshot(fresh), 'refresh')
        self.assertEqual(tab.visible_rows('name'), files.filter_rows(fresh, '', False))
        with self.assertRaises(ValueError):
            tab.visible_rows('invalid')
        tab.category = 'invalid'
        with self.assertRaises(ValueError):
            tab.visible_rows('name')
