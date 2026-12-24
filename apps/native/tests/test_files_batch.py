import errno
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock

from apps.native.files import scan_directory
from apps.native.files_batch import make_trash_batch, move_trash_batch
from apps.native.files_standard_trash import StandardTrashStore
from apps.native.files_trash import TrashStore


class BatchTrashTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.paths = tuple(self.home / (name + '.txt') for name in ('a', 'b', 'c'))
        for path in self.paths:
            path.write_text(path.stem)
        self.private = TrashStore(self.root / 'private')
        self.standard = StandardTrashStore(self.home, self.home / '.xdg')
        self.cancel = Event()

    def plan(self, paths=None, supported=lambda path: True):
        snapshot = scan_directory(str(self.home))
        return make_trash_batch(snapshot, snapshot['rows'],
                                tuple(map(str, self.paths if paths is None else paths)), supported)

    def test_ordered_standard_move_and_individual_restore(self):
        result = move_trash_batch(self.standard, self.plan(self.paths[::-1]), self.cancel)
        self.assertEqual((result.status, result.moved, result.unattempted), ('complete', 3, 0))
        rows, skipped = self.standard.list()
        self.assertEqual(skipped, 0)
        self.assertEqual({row['path'] for row in rows}, set(map(str, self.paths)))
        self.assertFalse(self.private.path.exists())
        for row in rows:
            self.standard.restore(row)
        self.assertEqual([p.read_text() for p in self.paths], ['a', 'b', 'c'])

    def test_pre_cancel_and_cancel_between_real_moves(self):
        class CancelAfterFirst(TrashStore):
            def put(inner, *args):
                result = super().put(*args)
                self.cancel.set()
                return result

        self.cancel.set()
        result = move_trash_batch(self.private, self.plan(), self.cancel)
        self.assertEqual((result.status, result.moved, result.unattempted), ('cancelled', 0, 3))
        self.assertFalse(self.private.path.exists())
        self.cancel.clear()
        result = move_trash_batch(CancelAfterFirst(self.private.path), self.plan(), self.cancel)
        self.assertEqual((result.status, result.moved, result.unattempted), ('cancelled', 1, 2))
        self.assertFalse(self.paths[0].exists())
        self.assertEqual([p.read_text() for p in self.paths[1:]], ['b', 'c'])
        rows, _ = self.private.list()
        self.assertEqual([row['path'] for row in rows], [str(self.paths[0])])
        self.private.restore(rows[0])
        self.assertEqual(self.paths[0].read_text(), 'a')

    def test_new_inode_stops_at_first_failure_with_partial_results(self):
        plan = self.plan()
        self.paths[1].rename(self.home / 'original')
        self.paths[1].write_text('replacement')
        result = move_trash_batch(self.private, plan, self.cancel)
        self.assertEqual((result.status, result.moved, result.unattempted), ('check-required', 1, 1))
        self.assertEqual(result.check_path, str(self.paths[1]))
        self.assertEqual(self.paths[1].read_text(), 'replacement')
        self.assertEqual(self.paths[2].read_text(), 'c')
        rows, _ = self.private.list()
        self.assertEqual([r['path'] for r in rows], [str(self.paths[0])])

    def test_only_os_errors_carry_errno_for_the_single_uncertain_item(self):
        plan = self.plan()
        for error, expected in ((OSError(errno.EDQUOT, 'internal'), errno.EDQUOT),
                                (OSError('internal'), None), (ValueError('internal'), None),
                                (RuntimeError('internal'), None)):
            for index in range(len(plan)):
                with self.subTest(error=error, index=index):
                    store = Mock()
                    store.put.side_effect = ['moved'] * index + [error]
                    result = move_trash_batch(store, plan, self.cancel)
                    self.assertEqual((result.status, result.moved, result.unattempted),
                                     ('check-required', index, len(plan) - index - 1))
                    self.assertEqual(result.check_path, plan[index][0])
                    self.assertEqual(result.error_number, expected)
                    self.assertNotIn('internal', repr(result).replace(repr(result.check_path), ''))
                    self.assertEqual(store.put.call_count, index + 1)

    def test_sync_failure_counts_known_move_but_stops(self):
        class Unsynced(TrashStore):
            def put(inner, *args):
                super().put(*args)
                return 'moved-unsynced'

        result = move_trash_batch(Unsynced(self.private.path), self.plan(), self.cancel)
        self.assertEqual((result.status, result.moved, result.unattempted), ('sync-warning', 1, 2))
        self.assertIsNone(result.error_number)
        self.assertEqual(result.check_path, str(self.paths[0]))
        self.assertEqual([p.read_text() for p in self.paths[1:]], ['b', 'c'])

    def test_unconfirmed_move_is_never_counted_as_verified(self):
        class Unconfirmed(TrashStore):
            def put(inner, *args):
                super().put(*args)
                return 'moved-unconfirmed'

        result = move_trash_batch(Unconfirmed(self.private.path), self.plan(), self.cancel)
        self.assertEqual((result.status, result.moved, result.unattempted), ('check-required', 0, 2))
        self.assertIsNone(result.error_number)
        self.assertEqual(result.check_path, str(self.paths[0]))
        self.assertFalse(self.paths[0].exists())
        self.assertEqual([p.read_text() for p in self.paths[1:]], ['b', 'c'])

    def test_plan_rejects_nonvisible_duplicate_ineligible_and_over_limit(self):
        folder = self.home / 'folder'
        folder.mkdir()
        linked = self.home / 'alias.txt'
        linked.hardlink_to(self.paths[0])
        for paths in ((), (self.paths[0],), (self.paths[1], self.paths[1]), (self.paths[1], folder),
                      (self.paths[1], self.home / 'absent.txt'), self.paths * 34):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                self.plan(paths)
        with self.assertRaises(ValueError):
            self.plan(self.paths[1:], supported=lambda path: path != str(self.paths[2]))
        snapshot = scan_directory(str(self.home))
        with self.assertRaises(ValueError):
            make_trash_batch(snapshot, [], (str(self.paths[1]),), lambda path: True)
        self.assertFalse(self.private.path.exists())
