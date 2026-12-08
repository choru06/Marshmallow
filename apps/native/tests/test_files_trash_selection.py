import unittest
from types import SimpleNamespace

from apps.native.files_trash_selection import TrashApproval


class TrashApprovalTests(unittest.TestCase):
    def setUp(self):
        self.approval = TrashApproval()
        self.tab = SimpleNamespace(snapshot={})
        self.store = object()
        self.record = {"id": "payload"}

    def prepare(self):
        return self.approval.prepare(self.store, self.tab, "restore", "payload", self.record)

    def test_approval_is_one_use(self):
        token = self.prepare()
        self.assertIs(self.approval.consume(self.store, self.tab, token, "restore", "payload"), self.record)
        self.assertIsNone(self.approval.consume(self.store, self.tab, token, "restore", "payload"))

    def test_changed_tab_snapshot_or_store_is_rejected(self):
        self.assertIsNone(self.approval.consume(object(), self.tab, self.prepare(), "restore", "payload"))
        other = SimpleNamespace(snapshot=self.tab.snapshot)
        self.assertIsNone(self.approval.consume(self.store, other, self.prepare(), "restore", "payload"))
        token = self.prepare()
        self.tab.snapshot = dict(self.tab.snapshot)
        self.assertIsNone(self.approval.consume(self.store, self.tab, token, "restore", "payload"))

    def test_cancel_and_wrong_operation_discard_approval(self):
        token = self.prepare()
        self.approval.clear()
        self.assertIsNone(self.approval.consume(self.store, self.tab, token, "restore", "payload"))
        token = self.prepare()
        self.assertIsNone(self.approval.consume(self.store, self.tab, token, "put", "payload"))
        self.assertIsNone(self.approval.consume(self.store, self.tab, token, "restore", "payload"))
