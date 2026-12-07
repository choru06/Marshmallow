import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from apps.native.files_trash import TrashStore, identity, directory_identity
from apps.native.files_trash_selection import TrashApproval, eligible, invalidate_trash_snapshots


class TrashSelectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        source = home / 'document.blend'
        source.write_bytes(b'original')
        self.path = str(source)
        self.store = TrashStore(home, home / 'data')
        self.snapshot = {'trashDirectoryIdentity': directory_identity(home.stat()),
                         'trashIdentities': {self.path: identity(source.stat())}}
        self.tab = SimpleNamespace(snapshot=self.snapshot)
        self.rows = [{'path': self.path, 'kind': 'file'}]
        self.approval = TrashApproval()

    def test_approval_is_one_use_and_preserves_snapshot_identity(self):
        token = self.approval.prepare(self.store, self.tab, self.rows, self.path)
        self.assertTrue(token)
        self.assertEqual(self.approval.consume(self.store, self.tab, self.rows, token),
                         (self.path, self.snapshot['trashIdentities'][self.path],
                          self.snapshot['trashDirectoryIdentity']))
        self.assertIsNone(self.approval.consume(self.store, self.tab, self.rows, token))

    def test_changed_tab_or_snapshot_rejects_approval(self):
        for other in (SimpleNamespace(snapshot=self.snapshot), self.tab):
            self.tab.snapshot = self.snapshot
            token = self.approval.prepare(self.store, self.tab, self.rows, self.path)
            if other is self.tab:
                other.snapshot = dict(self.snapshot)
            self.assertIsNone(self.approval.consume(self.store, other, self.rows, token))

    def test_cancel_hidden_and_invalid_token(self):
        token = self.approval.prepare(self.store, self.tab, self.rows, self.path)
        self.approval.clear()
        self.assertIsNone(self.approval.consume(self.store, self.tab, self.rows, token))
        token = self.approval.prepare(self.store, self.tab, self.rows, self.path)
        self.assertIsNone(self.approval.consume(self.store, self.tab, [], token))
        self.assertFalse(self.approval.prepare(self.store, self.tab, [], self.path))
        self.assertFalse(self.approval.prepare(None, self.tab, self.rows, self.path))
        token = self.approval.prepare(self.store, self.tab, self.rows, self.path)
        self.assertIsNone(self.approval.consume(self.store, self.tab, self.rows, 'other'))
        self.assertIsNone(self.approval.consume(self.store, self.tab, self.rows, token))

    def test_all_cached_tabs_invalidated_without_mutating_shared_snapshot(self):
        other = SimpleNamespace(snapshot=self.snapshot)
        token = self.approval.prepare(self.store, self.tab, self.rows, self.path)
        invalidate_trash_snapshots([self.tab, other])
        self.assertFalse(eligible(self.store, self.tab.snapshot, self.rows, self.path))
        self.assertFalse(eligible(self.store, other.snapshot, self.rows, self.path))
        self.assertTrue(eligible(self.store, self.snapshot, self.rows, self.path))
        self.assertIsNone(self.approval.consume(self.store, self.tab, self.rows, token))
