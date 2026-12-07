import unittest
from types import SimpleNamespace

from apps.native.files_open_request import OpenDispatch


class OpenDispatchTests(unittest.TestCase):
    def setUp(self):
        self.path = '/work/a.txt'
        self.rows = [{'path': self.path, 'canOpen': True}]
        self.tab = SimpleNamespace(snapshot={'rows': self.rows}, query='', hidden=False)
        self.dispatch = OpenDispatch()

    def test_valid_request_is_consumed_once(self):
        self.dispatch.begin(self.tab, self.path)
        self.assertEqual(self.dispatch.consume(self.tab, self.rows), self.path)
        self.assertEqual(self.dispatch.consume(self.tab, self.rows), '')

    def test_filter_away_then_back_cannot_revive_cancelled_request(self):
        self.dispatch.begin(self.tab, self.path)
        self.tab.query = 'other'
        self.dispatch.cancel()
        self.tab.query = ''
        self.assertEqual(self.dispatch.consume(self.tab, self.rows), '')

    def test_changed_tab_or_snapshot_is_rejected(self):
        self.dispatch.begin(self.tab, self.path)
        other = SimpleNamespace(snapshot=self.tab.snapshot, query='', hidden=False)
        self.assertEqual(self.dispatch.consume(other, self.rows), '')
        self.dispatch.begin(self.tab, self.path)
        self.tab.snapshot = dict(self.tab.snapshot)
        self.assertEqual(self.dispatch.consume(self.tab, self.rows), '')

    def test_filter_and_visibility_checked_even_without_signal(self):
        self.dispatch.begin(self.tab, self.path)
        self.tab.hidden = True
        self.assertEqual(self.dispatch.consume(self.tab, self.rows), '')
        self.dispatch.begin(self.tab, self.path)
        self.assertEqual(self.dispatch.consume(self.tab, []), '')
        self.dispatch.begin(self.tab, self.path)
        self.assertEqual(self.dispatch.consume(self.tab, [{'path': self.path, 'canOpen': False}]), '')
