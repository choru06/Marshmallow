import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from apps.native.files_trash import TrashStore, identity, directory_identity
from apps.native.files_batch import Selection, BatchApproval, move_batch, MAX_BATCH


class BatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.store = TrashStore(home, home / 'data')
        self.work = home / 'work'
        self.work.mkdir()
        self.paths = [str(self.work / name) for name in ('a.txt', '한글.blend', 'z.txt')]
        for path in self.paths:
            Path(path).write_text(path)
        self.snapshot = {'trashDirectoryIdentity': directory_identity(self.work.stat()),
                         'trashIdentities': {p: identity(Path(p).stat()) for p in self.paths}}
        self.tab = SimpleNamespace(snapshot=self.snapshot)
        self.rows = [{'path': p, 'kind': 'file'} for p in self.paths]
        self.selection = Selection()
        self.approval = BatchApproval()

    def allowed(self):
        return self.selection.allowed(self.store, self.snapshot, self.rows)

    def args(self):
        self.selection.select_all(self.allowed())
        token = self.approval.prepare(self.store, self.tab, self.rows, self.selection.paths)
        self.assertTrue(token)
        return self.approval.consume(self.store, self.tab, self.rows, self.selection.paths, token)

    def test_selection_toggle_and_bounded_select_all(self):
        allowed = self.allowed()
        self.assertTrue(self.selection.toggle(self.paths[0], allowed))
        self.assertFalse(self.selection.toggle('/outside', allowed))
        self.assertTrue(self.selection.toggle(self.paths[1], allowed))
        self.assertTrue(self.selection.toggle(self.paths[0], allowed))
        self.assertEqual(self.selection.paths, (self.paths[1],))
        self.assertFalse(self.selection.select_all(tuple(str(n) for n in range(MAX_BATCH + 1))))
        self.assertEqual(self.selection.paths, (self.paths[1],))
        self.assertTrue(self.selection.select_all(allowed))
        self.assertEqual(self.selection.paths, tuple(self.paths))
        self.selection.clear()
        self.assertEqual(self.selection.paths, ())

    def test_approval_one_use_and_selection_change(self):
        self.selection.select_all(self.allowed())
        token = self.approval.prepare(self.store, self.tab, self.rows, self.selection.paths)
        self.assertIsNone(self.approval.consume(self.store, self.tab, self.rows, self.paths[:1], token))
        self.assertIsNone(self.approval.consume(self.store, self.tab, self.rows, self.selection.paths, token))
        token = self.approval.prepare(self.store, self.tab, self.rows, self.selection.paths)
        other = SimpleNamespace(snapshot=self.snapshot)
        self.assertIsNone(self.approval.consume(self.store, other, self.rows, self.selection.paths, token))
        token = self.approval.prepare(self.store, self.tab, self.rows, self.selection.paths)
        self.assertIsNone(self.approval.consume(self.store, self.tab, self.rows[:-1], self.selection.paths, token))
        self.assertFalse(self.approval.prepare(self.store, self.tab, self.rows, [self.paths[0]] * 2))
        self.assertFalse(self.approval.prepare(self.store, self.tab, self.rows, ['/outside']))

    def test_move_all_and_restore(self):
        result = move_batch(self.store, self.args(), Event())
        self.assertEqual((result.moved, result.unattempted, result.reason), (3, 0, 'done'))
        self.assertTrue(all(not Path(p).exists() for p in self.paths))
        for entry in self.store.entries().entries:
            self.assertTrue(self.store.restore(entry))
        self.assertTrue(all(Path(p).read_text() == p for p in self.paths))

    def test_stop_at_changed_file_preserves_remaining(self):
        args = self.args()
        Path(self.paths[1]).write_text('changed')
        result = move_batch(self.store, args, Event())
        self.assertEqual((result.moved, result.unattempted, result.reason), (1, 1, 'uncertain'))
        self.assertFalse(Path(self.paths[0]).exists())
        self.assertEqual(Path(self.paths[1]).read_text(), 'changed')
        self.assertEqual(Path(self.paths[2]).read_text(), self.paths[2])
        self.assertEqual(len(self.store.entries().entries), 1)

    def test_cancel_between_files(self):
        args = self.args()
        cancel = Event()
        real = self.store.trash
        def first(*args):
            result = real(*args)
            cancel.set()
            return result
        with patch.object(self.store, 'trash', side_effect=first):
            result = move_batch(self.store, args, cancel)
        self.assertEqual((result.moved, result.unattempted, result.reason), (1, 2, 'cancelled'))
        self.assertTrue(all(Path(p).exists() for p in self.paths[1:]))

    def test_sync_warning_stops_after_committed_move(self):
        args = self.args()
        real = self.store.trash
        def unsynced(*args):
            entry, _ = real(*args)
            return entry, False
        with patch.object(self.store, 'trash', side_effect=unsynced):
            result = move_batch(self.store, args, Event())
        self.assertEqual((result.moved, result.unattempted, result.reason), (1, 2, 'sync'))
        self.assertEqual(len(self.store.entries().entries), 1)
        self.assertTrue(all(Path(p).exists() for p in self.paths[1:]))

    def test_empty_duplicate_or_over_limit_rejected_before_io(self):
        args = self.args()
        for invalid in ((), (args[0], args[0]), (args[0],) * (MAX_BATCH + 1)):
            with self.assertRaises(ValueError):
                move_batch(self.store, invalid, Event())
        self.assertTrue(all(Path(p).exists() for p in self.paths))
