import unittest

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

    def test_view_index_shared_then_invalidated_on_refresh(self):
        first = self.tabs.active
        old = dict(snapshot('/home'), rows=[
            dict(name='old.txt', hidden=False, kind='file', size=1, modifiedMs=1)])
        first.commit(old, 'refresh')
        first.query = 'old'
        self.assertEqual(first.visible_rows('size'), old['rows'])
        self.tabs.new()
        second = self.tabs.active
        self.assertIs(second._view, first._view)
        self.assertEqual(second.visible_rows('size'), old['rows'])
        fresh = dict(snapshot('/home'), rows=[
            dict(name='new.txt', hidden=False, kind='file', size=2, modifiedMs=2)])
        second.commit(fresh, 'refresh')
        self.assertIsNot(second._view, first._view)
        self.assertEqual(second.visible_rows('size'), fresh['rows'])
        self.assertEqual(first.visible_rows('size'), old['rows'])
        self.assertEqual(second.query, '')
