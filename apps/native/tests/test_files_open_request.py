import unittest
from types import SimpleNamespace

from apps.native.files_open_request import OpenDispatch


class OpenDispatchTests(unittest.TestCase):
    def setUp(self):
        self.path = "/work/작업.txt"
        self.rows = [{"path": self.path, "canOpen": True}]
        self.tab = SimpleNamespace(snapshot={"rows": self.rows}, query="", hidden=False, category="all")
        self.dispatch = OpenDispatch()
        self.identity = (1, 2, 3, 4)

    def prepare(self):
        self.dispatch.begin(self.tab, self.path, self.identity)

    def test_valid_request_is_consumed_once(self):
        self.prepare()
        result = self.dispatch.consume(self.tab, self.rows)
        self.assertEqual((result.path, result.identity), (self.path, self.identity))
        self.assertIsNone(self.dispatch.consume(self.tab, self.rows))

    def test_cancelled_request_cannot_be_revived(self):
        self.prepare()
        self.dispatch.cancel()
        self.assertIsNone(self.dispatch.consume(self.tab, self.rows))

    def test_changed_tab_or_snapshot_is_rejected(self):
        self.prepare()
        other = SimpleNamespace(**vars(self.tab))
        self.assertIsNone(self.dispatch.consume(other, self.rows))
        self.prepare()
        self.tab.snapshot = dict(self.tab.snapshot)
        self.assertIsNone(self.dispatch.consume(self.tab, self.rows))

    def test_filter_and_visibility_checked_even_without_signal(self):
        for name, value in (("query", "different"), ("hidden", True), ("category", "documents")):
            with self.subTest(filter=name):
                previous = getattr(self.tab, name)
                self.prepare()
                setattr(self.tab, name, value)
                self.assertIsNone(self.dispatch.consume(self.tab, self.rows))
                setattr(self.tab, name, previous)
        for rows in ([], [{"path": self.path, "canOpen": False}]):
            self.prepare()
            self.assertIsNone(self.dispatch.consume(self.tab, rows))
