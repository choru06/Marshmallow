import unittest
from types import SimpleNamespace

from apps.native.files_operation_tabs import invalidate_operation_snapshots


class OperationTabsTests(unittest.TestCase):
    def test_shared_snapshots_are_replaced_not_mutated(self):
        snapshot = {'path': '/work', 'rows': [{'path': '/work/a'}],
                    'directoryIdentity': (1, 2, 3), 'mutationIdentities': {'a': (1,)},
                    'identities': {'a': (2,)}}
        first = SimpleNamespace(snapshot=snapshot)
        second = SimpleNamespace(snapshot=snapshot)
        invalidate_operation_snapshots([first, second])
        self.assertIsNot(first.snapshot, snapshot)
        self.assertIsNot(second.snapshot, snapshot)
        self.assertEqual(snapshot['directoryIdentity'], (1, 2, 3))
        for tab in (first, second):
            self.assertIsNone(tab.snapshot['directoryIdentity'])
            self.assertEqual(tab.snapshot['mutationIdentities'], {})
            self.assertIs(tab.snapshot['rows'], snapshot['rows'])
            self.assertEqual(tab.snapshot['identities'], snapshot['identities'])

    def test_empty_and_unrelated_tabs_remain_readable(self):
        empty = SimpleNamespace(snapshot={'path': '', 'rows': []})
        other = SimpleNamespace(snapshot={'path': '/else', 'rows': [], 'directoryIdentity': (2,)})
        invalidate_operation_snapshots([empty, other])
        self.assertEqual(empty.snapshot['path'], '')
        self.assertEqual(other.snapshot['path'], '/else')
        self.assertIsNone(other.snapshot['directoryIdentity'])
        self.assertEqual(other.snapshot['rows'], [])
