import unittest
from apps.native.files_copy_selection import CopySelection, make_plan
from apps.native.files_batch_copy import MAX_BATCH


class SelectionCostTests(unittest.TestCase):
    def test_plan_only_checks_selected_identities(self):
        class Selected(dict):
            def __contains__(self, key):
                if key != '/work/selected':
                    raise AssertionError('unselected identity inspected')
                return super().__contains__(key)
        rows = [{'path': f'/work/{i}', 'kind': 'file'} for i in range(4999)]
        rows.append({'path': '/work/selected', 'kind': 'file'})
        snapshot = {'directoryIdentity': (1, 2, 16384),
                    'identities': Selected({'/work/selected': (1, 3, 5, 6, 7)}),
                    'mutationIdentities': Selected({'/work/selected': (1, 3, 33152, 5, 6, 7)})}
        plan = make_plan(snapshot, rows, ['/work/selected'])
        self.assertEqual(plan.total, 5)
        self.assertEqual(plan.items[0].path, '/work/selected')
        with self.assertRaises(ValueError):
            make_plan(snapshot, rows[:-1], ['/work/selected'])

    def test_select_all_stops_after_limit_without_changing_selection(self):
        class Bounded(dict):
            def items(self):
                for i in range(MAX_BATCH + 1):
                    yield f'/work/{i}', 'file'
                raise AssertionError('enumerated past the selection limit')
        selection = CopySelection({}, [])
        selection.paths = ('/work/old',)
        selection.allowed = Bounded()
        self.assertFalse(selection.select_all_files())
        self.assertEqual(selection.paths, ('/work/old',))
