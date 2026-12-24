import errno
import unittest

from apps.native.files_batch_copy import BatchItem, BatchResult
from apps.native.files_copy_selection import CopySelection, make_plan, selection_path_text
from apps.native.files_progress import CopyProgress


class CopySelectionTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{'path': '/work/a', 'kind': 'file'},
                     {'path': '/work/b', 'kind': 'file'},
                     {'path': '/work/folder', 'kind': 'directory'},
                     {'path': '/work/link', 'kind': 'link'}]
        self.snapshot = {'directoryIdentity': (1, 2, 16384),
                         'identities': {'/work/a': (1, 3, 5, 6, 7), '/work/b': (1, 4, 9, 6, 7)},
                         'mutationIdentities': {'/work/a': (1, 3, 33152, 5, 6, 7),
                                                '/work/b': (1, 4, 33152, 9, 6, 7),
                                                '/work/folder': (1, 5, 16832, 4096, 6, 7)}}
        self.selection = CopySelection(self.snapshot, self.rows)

    def test_selection_must_be_files_or_one_folder(self):
        self.assertTrue(self.selection.toggle('/work/folder'))
        self.assertFalse(self.selection.toggle('/work/a'))
        self.assertEqual(self.selection.paths, ('/work/folder',))
        self.assertTrue(self.selection.toggle('/work/folder'))
        self.assertTrue(self.selection.toggle('/work/a'))
        self.assertTrue(self.selection.toggle('/work/b'))
        self.assertFalse(self.selection.toggle('/work/folder'))
        self.assertFalse(self.selection.toggle('/work/link'))
        self.assertEqual(self.selection.paths, ('/work/a', '/work/b'))

    def test_select_all_files_and_limit(self):
        self.selection.toggle('/work/folder')
        self.assertTrue(self.selection.select_all_files())
        self.assertEqual(self.selection.paths, ('/work/a', '/work/b'))
        self.selection.allowed.update({f'/work/{i}': 'file' for i in range(100)})
        self.assertFalse(self.selection.select_all_files())
        self.assertEqual(self.selection.paths, ('/work/a', '/work/b'))
        for i in range(98):
            self.assertTrue(self.selection.toggle(f'/work/{i}'))
        self.assertFalse(self.selection.toggle('/work/99'))

    def test_plan_is_immutable_and_keeps_source_identity(self):
        plan = make_plan(self.snapshot, self.rows, ('/work/a', '/work/b'))
        self.assertEqual(plan.kind, 'batch')
        self.assertEqual(plan.total, 14)
        self.assertEqual(plan.items[0].expected, (1, 3, 5, 6, 7))
        self.snapshot['identities']['/work/a'] = (1, 3, 8, 6, 7)
        self.assertEqual(plan.items[0].expected, (1, 3, 5, 6, 7))
        folder = make_plan(self.snapshot, self.rows, ('/work/folder',))
        self.assertEqual(folder.kind, 'folder')
        self.assertIsNone(folder.total)
        self.assertEqual(folder.items[0].entry, self.snapshot['mutationIdentities']['/work/folder'])

    def test_reject_duplicate_hidden_and_invalidated_selection(self):
        for paths in ((), ('/work/a', '/work/a'), ('/work/a', '/work/folder'), ('/work/link',)):
            with self.assertRaises(ValueError):
                make_plan(self.snapshot, self.rows, paths)
        with self.assertRaises(ValueError):
            make_plan(self.snapshot, self.rows[1:], ('/work/a',))
        self.snapshot['directoryIdentity'] = None
        with self.assertRaises(ValueError):
            make_plan(self.snapshot, self.rows, ('/work/a',))

    def test_remaining_plan_requires_exact_approved_suffix_and_known_stop(self):
        from apps.native.files_copy_selection import remaining_batch_plan
        plan = make_plan(self.snapshot, self.rows, ('/work/a', '/work/b'))
        a, b = (BatchItem(item.path, item.expected) for item in plan.items)
        for result, offset in (
                (BatchResult('collision', (), a, (b,), errno.EEXIST), 1),
                (BatchResult('cancelled', (), None, (a, b)), 0),
                (BatchResult('cancelled', (a,), None, (b,)), 1),
                (BatchResult('cancelled', (), a, (b,)), 1)):
            with self.subTest(result=result):
                remaining = remaining_batch_plan(plan, result)
                self.assertEqual(remaining.kind, 'batch')
                self.assertEqual(remaining.items, plan.items[offset:])
                self.assertEqual(remaining.parent_id, plan.parent_id)
                self.assertEqual(remaining.total, 9 if offset else 14)
        stale = BatchItem(b.path, a.expected)
        for result in (BatchResult('collision', (a,), b, (), errno.EEXIST),
                       BatchResult('collision', (a,), None, (b,), errno.EEXIST),
                       BatchResult('collision', (), a, (b,), errno.EFBIG),
                       BatchResult('cancelled', (a,), None, (b,), errno.EIO),
                       BatchResult('cancelled', (), None, (b,)),
                       BatchResult('cancelled', (a,), None, (a, b)),
                       BatchResult('cancelled', (a,), None, (stale,)),
                       BatchResult('cancelled', (), None, (b, a)),
                       BatchResult('cleanup-warning', (a,), None, (b,)),
                       BatchResult('check-required', (), a, (b,), errno.EFBIG),
                       BatchResult('unknown', (), a, (b,))):
            with self.subTest(result=result):
                self.assertIsNone(remaining_batch_plan(plan, result))

    def test_unknown_progress_then_fixed_total(self):
        progress = CopyProgress()
        self.assertEqual(progress.percent, -1)
        progress.report(0, 10)
        self.assertEqual(progress.percent, 0)
        progress.report(5, 10)
        self.assertEqual(progress.percent, 50)
        progress.report(10, 10)
        self.assertEqual(progress.percent, 99)
        with self.assertRaises(ValueError):
            progress.report(10, 11)
        with self.assertRaises(ValueError):
            progress.report(9, 10)

    def test_zero_total_and_single_file_progress_compatible(self):
        empty = CopyProgress()
        empty.report(0, 0)
        self.assertEqual(empty.percent, 0)
        progress = CopyProgress(8)
        progress.update(4)
        self.assertEqual(progress.percent, 50)


class PathListTests(unittest.TestCase):
    def fixture(self, names):
        rows = [{'path': name, 'kind': 'file'} for name in names]
        snapshot = {'directoryIdentity': (1,2,16384),
                    'identities': {name:(1,i+3,5,6,7) for i,name in enumerate(names)},
                    'mutationIdentities': {name:(1,i+3,33152,5,6,7) for i,name in enumerate(names)}}
        return snapshot, rows

    def test_paths_keep_selection_order_and_exact_spelling(self):
        names = ['/work/한글 #%.blend', '/work/Cafe\u0301.png', '/work/Café.png']
        snapshot, rows = self.fixture(names)
        selected = CopySelection(snapshot,rows)
        for name in reversed(names):
            self.assertTrue(selected.toggle(name))
        self.assertEqual(selection_path_text(snapshot,rows,selected.paths),'\n'.join(reversed(names)))
        self.assertEqual(selected.paths,tuple(reversed(names)))

    def test_rejects_hidden_duplicate_unsafe_or_over_limit(self):
        names = ['/work/a','/work/b'] + ['/work/item'+ch+'name' for ch in ['\n','\r','\t','\u2028','\u2029','\u202e','\x85']]
        snapshot, rows = self.fixture(names)
        for paths in [(),(names[0],names[0]),('/work/absent',),*(tuple([names[0],name]) for name in names[2:])]:
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                selection_path_text(snapshot,rows,paths)
        with self.assertRaises(ValueError):
            selection_path_text(snapshot,rows[1:],(names[0],))
        names = ['/work/'+str(i) for i in range(101)]
        snapshot,rows = self.fixture(names)
        self.assertEqual(selection_path_text(snapshot,rows,names[:100]),'\n'.join(names[:100]))
        with self.assertRaises(ValueError):
            selection_path_text(snapshot,rows,names)
