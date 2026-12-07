import unittest

from apps.native.files_tabs import BrowserTabs, MAX_HISTORY, MAX_TABS, RefreshQueue, retains_selection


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


class RefreshTests(unittest.TestCase):
    def test_events_coalesce_and_stale_tokens_are_rejected(self):
        queue = RefreshQueue()
        queue.reset('/a')
        self.assertFalse(queue.request('/b'))
        self.assertIsNone(queue.take())
        for _ in range(100):
            self.assertTrue(queue.request('/a'))
        token = queue.take()
        self.assertTrue(queue.current(token))
        self.assertIsNone(queue.take())
        queue.request('/a')
        self.assertTrue(queue.pending)
        queue.reset('/a', catch_up=True)
        self.assertFalse(queue.current(token), 'a different tab at the same path invalidates the old token')
        next_token = queue.take()
        queue.invalidate(requeue=True)
        self.assertFalse(queue.current(next_token))
        self.assertTrue(queue.pending)
        queue.reset('/b')
        self.assertFalse(queue.request('/a'))
        self.assertIsNone(queue.take())
        queue.reset('', catch_up=True)
        self.assertFalse(queue.pending)

    def test_selection_requires_same_exact_entry(self):
        before = {'path': '/a', 'selectionIdentities': {'/a/é.txt': (1, 2, 3), '/a/folder': (1, 4, 5)}}
        after = {'path': '/a', 'selectionIdentities': {'/a/é.txt': (1, 2, 3), '/a/folder': (1, 9, 5)}}
        self.assertTrue(retains_selection(before, after, '/a/é.txt'))
        self.assertFalse(retains_selection(before, after, '/a/folder'))
        self.assertFalse(retains_selection(before, after, '/a/e\u0301.txt'))
        self.assertFalse(retains_selection(before, after, '/a/missing'))
        self.assertFalse(retains_selection(before, dict(after, path='/b'), '/a/é.txt'))
