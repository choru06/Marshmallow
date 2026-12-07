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

    def test_reopen_restores_navigation_with_fresh_snapshot(self):
        self.tabs.new()
        tab = self.tabs.active
        tab.commit(snapshot('/work'), 'open')
        tab.commit(snapshot('/render'), 'open')
        tab.commit(snapshot('/work'), 'back')
        tab.query, tab.hidden, tab.grid, tab.error = 'scene', True, True, 'stale'
        self.assertTrue(self.tabs.close_current())
        self.assertEqual(self.tabs.reopen_path, '/work')
        fresh = snapshot('/work')
        self.assertTrue(self.tabs.reopen(fresh))
        restored = self.tabs.active
        self.assertIs(restored.snapshot, fresh)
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
